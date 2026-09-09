from __future__ import annotations

import hashlib
import hmac
import json
import os
import sqlite3
from pathlib import Path

from getinfo.dossiers.golden_benchmark import (
    _explicit_source_family,
    build_golden_dossier_manifest,
    evaluate_golden_dossier_manifest,
    evaluate_persisted_golden_dossier,
    load_golden_dossier_cases,
)
from getinfo.dossiers.golden_artifact_package import render_golden_artifact_package
from getinfo.dossiers.service import DossierService
from getinfo.dossiers.sqlite_repository import SQLiteDossierRepository


ROOT = Path(__file__).resolve().parents[2]
NOW = "2026-07-15T00:00:00Z"


def test_explicit_source_family_reads_governed_nested_metadata() -> None:
    assert _explicit_source_family(
        {"candidate_raw": {"source_family": "primary_implementation"}}
    ) == "primary_implementation"
    assert _explicit_source_family(
        {"source_universe": {"family_id": "official_benchmark"}}
    ) == "official_benchmark"


def _database() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript((ROOT / "src" / "getinfo" / "storage" / "schema.sql").read_text(encoding="utf-8"))
    return conn


def _seed_dossier(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        INSERT INTO research_dossiers
          (id, slug, title, thesis, status, maturity, priority, privacy_scope,
           primary_topic_id, version, created_at, updated_at, raw_json)
        VALUES (?, ?, ?, ?, 'investigating', 'investigating', 'P0', 'private', ?, 1, ?, ?, ?)
        """,
        (
            "dossier_live",
            "kernel-design-autoresearch",
            "Kernel design autoresearch",
            "Measured loops can transfer into research operations.",
            "topic_autoresearch",
            NOW,
            NOW,
            json.dumps({"golden_case_id": "kernel_design_autoresearch"}),
        ),
    )
    conn.execute(
        """
        INSERT INTO source_documents
          (id, normalized_event_id, raw_event_id, source_url, title, source_type,
           privacy_scope, license_status, extraction_method, original_artifact_id,
           original_path, raw_json, created_at, updated_at)
        VALUES ('doc_primary', NULL, NULL, 'https://example.test/primary', 'Primary source',
                'official_code', 'public', 'private_review_required', 'fixture', NULL,
                NULL, ?, ?, ?)
        """,
        (json.dumps({"provenance": {"source_family": "official_code"}}), NOW, NOW),
    )
    conn.execute(
        """
        INSERT INTO document_chunks
          (id, document_id, chunk_index, block_ids_json, text, char_count,
           content_hash, raw_json, created_at)
        VALUES ('chunk_primary', 'doc_primary', 0, '[]', ?, ?, 'hash', '{}', ?)
        """,
        ("Grounded primary-source text. " * 20, len("Grounded primary-source text. " * 20), NOW),
    )
    conn.execute(
        """
        INSERT INTO source_documents
          (id, normalized_event_id, raw_event_id, source_url, title, source_type,
           privacy_scope, license_status, extraction_method, original_artifact_id,
           original_path, raw_json, created_at, updated_at)
        VALUES ('doc_orphan', NULL, NULL, 'https://example.test/orphan', 'No chunks',
                'paper', 'public', 'private_review_required', 'fixture', NULL,
                NULL, ?, ?, ?)
        """,
        (json.dumps({"provenance": {"source_family": "paper"}}), NOW, NOW),
    )
    for evidence_id, document_id in (("evidence_primary", "doc_primary"), ("evidence_orphan", "doc_orphan")):
        conn.execute(
            """
            INSERT INTO dossier_evidence
              (id, dossier_id, evidence_id, evidence_type, ref_type, ref_id,
               source_document_id, document_chunk_id, relation_type, claim_type,
               confidence, privacy_scope, position, added_at, raw_json)
            VALUES (?, 'dossier_live', ?, 'document', 'source_document', ?, ?, NULL,
                    'supports', 'fact', 0.9, 'public', 0, ?, '{}')
            """,
            (f"de_{evidence_id}", evidence_id, document_id, document_id, NOW),
        )
    for depth in range(3):
        conn.execute(
            """
            INSERT INTO dossier_questions
              (id, dossier_id, parent_question_id, question_text, status, priority,
               depth, answer_summary, evidence_ids_json, version, created_at, updated_at, raw_json)
            VALUES (?, 'dossier_live', ?, ?, 'answered', 'P0', ?, NULL, '[]', 1, ?, ?, '{}')
            """,
            (f"question_{depth}", f"question_{depth - 1}" if depth else None, f"Question {depth}", depth, NOW, NOW),
        )
    conn.execute(
        """
        INSERT INTO dossier_hypotheses
          (id, dossier_id, question_id, title, statement, status, confidence,
           falsification_criteria, evidence_ids_json, version, created_at, updated_at, raw_json)
        VALUES ('hypothesis_1', 'dossier_live', 'question_2', 'Transfer hypothesis',
                'Measured loops transfer to collector optimization.', 'active', 0.7,
                'No gain over a frozen collector baseline.', '["evidence_primary"]', 1, ?, ?, '{}')
        """,
        (NOW, NOW),
    )
    conn.execute(
        """
        INSERT INTO dossier_forecasts
          (id, dossier_id, hypothesis_id, title, forecast_text, horizon, status,
           confidence, trigger_conditions_json, disconfirming_conditions_json,
           evidence_ids_json, version, created_at, updated_at, raw_json)
        VALUES ('forecast_1', 'dossier_live', 'hypothesis_1', 'Adoption',
                'Research loops spread to agent harnesses.', '12 months', 'active', 0.6,
                '["public benchmark"]', '["no repeatable gains"]', '["evidence_primary"]',
                1, ?, ?, '{}')
        """,
        (NOW, NOW),
    )
    conn.execute(
        """
        INSERT INTO experiment_runs
          (id, run_id, analysis_artifact_id, topic_id, status, experiment_type,
           title, plan_json, started_at, finished_at, raw_json)
        VALUES ('experiment_1', 'golden_live_run', NULL, 'topic_autoresearch', 'executed_passed',
                'collector_autoresearch', 'Collector grounding yield',
                '{"evidence_ids":["evidence_primary"]}', ?, ?, '{}')
        """,
        (NOW, NOW),
    )
    metrics = {
        "measurement_class": "research_outcome",
        "run_id": "golden_live_run",
        "topic_id": "topic_autoresearch",
        "evidence_ids": ["evidence_primary"],
        "metric_name": "document_grounding_yield",
        "baseline_score": 0.61,
        "candidate_score": 0.74,
        "delta": 0.13,
        "minimum_delta": 0.05,
        "passed_threshold": True,
    }
    conn.execute(
        """
        INSERT INTO result_evaluations
          (id, experiment_run_id, status, metric_json, finding, raw_json, created_at)
        VALUES ('evaluation_1', 'experiment_1', 'passed', ?, 'Candidate improved.', ?, ?)
        """,
        (
            json.dumps(metrics),
            json.dumps(
                {
                    "source": "guarded_experiment_executor",
                    "measurement_class": "research_outcome",
                    "run_id": "golden_live_run",
                    "topic_id": "topic_autoresearch",
                    "evidence_ids": ["evidence_primary"],
                }
            ),
            NOW,
        ),
    )
    conn.execute(
        """
        INSERT INTO experiment_decisions
          (id, experiment_run_id, topic_id, decision_type, status, metric_json,
           rationale, proposal_uri, raw_json, created_at, updated_at)
        VALUES ('decision_1', 'experiment_1', 'topic_autoresearch', 'keep_proposal',
                'proposal', ?, 'Measured improvement.', NULL, '{}', ?, ?)
        """,
        (json.dumps(metrics), NOW, NOW),
    )
    action_json = {
        "candidate_id": "candidate_action_1",
        "action_kind": "adopt_system_method",
        "evidence_ids": ["evidence_primary"],
        "outcome": {
            "execution_summary": "Compiled the measured-loop method into an AutoResearch proposal.",
            "artifact_paths": ["artifacts/research-actions/action_1.json"],
        },
    }
    conn.execute(
        """
        INSERT INTO research_action_items
          (id, cycle_id, topic_id, action_type, status, priority, target_ref_type,
           target_ref_id, action_json, created_at, updated_at)
        VALUES ('action_1', 'golden_live_run', 'topic_autoresearch', 'adopt_system_method',
                'completed_validated', 'p0', 'method_pattern', 'autoresearch', ?, ?, ?)
        """,
        (json.dumps(action_json), NOW, NOW),
    )
    conn.commit()
    DossierService(SQLiteDossierRepository(conn)).snapshot("dossier_live")


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _insert_component_receipt(
    conn: sqlite3.Connection,
    root: Path,
    *,
    artifact_id: str,
    artifact_type: str,
    payload: dict,
    content_sha256: str | None = None,
    run_id: str = "golden_live_run",
) -> Path:
    receipt = {
        "schemaVersion": 1,
        "artifact_type": artifact_type,
        "producer": "getinfo.golden_runtime.v1",
        "dossier_id": "dossier_live",
        "case_id": "kernel_design_autoresearch",
        "dossier_snapshot_sha256": _latest_snapshot_sha256(conn),
        "run_id": run_id,
        "payload": payload,
    }
    key = os.environ["GETINFO_HARNESS_INTEGRITY_KEY"].encode("utf-8")
    receipt["integrity"] = {
        "algorithm": "hmac-sha256",
        "signature": hmac.new(
            key,
            json.dumps(
                receipt,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8"),
            hashlib.sha256,
        ).hexdigest(),
    }
    path = root / f"{artifact_id}.json"
    path.write_text(
        json.dumps(receipt, ensure_ascii=False, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    conn.execute(
        """
        INSERT INTO artifacts
          (id, run_id, raw_event_id, artifact_type, uri, content_sha256,
           media_type, size_bytes, created_at, raw_json)
        VALUES (?, ?, NULL, ?, ?, ?, 'application/json', ?, ?, '{}')
        """,
        (
            artifact_id,
            run_id,
            artifact_type,
            str(path),
            content_sha256 or _sha256(path),
            path.stat().st_size,
            NOW,
        ),
    )
    conn.execute(
        "UPDATE artifacts SET raw_json=? WHERE id=?",
        (
            json.dumps(
                {"producer": "golden_runtime", "integrity": "hmac-sha256"},
                sort_keys=True,
            ),
            artifact_id,
        ),
    )
    return path


def _latest_snapshot_sha256(conn: sqlite3.Connection) -> str:
    row = conn.execute(
        """
        SELECT content_sha256 FROM dossier_snapshots
        WHERE dossier_id='dossier_live'
        ORDER BY dossier_version DESC, created_at DESC
        LIMIT 1
        """
    ).fetchone()
    assert row is not None
    return str(row[0])


def _refresh_snapshot(conn: sqlite3.Connection) -> None:
    conn.execute(
        "UPDATE research_dossiers SET version=version+1, updated_at=? WHERE id='dossier_live'",
        (NOW,),
    )
    conn.execute(
        """
        INSERT INTO dossier_events
          (id, dossier_id, sequence_no, event_type, actor_type, actor_id, payload_json, created_at)
        VALUES ('event_refresh', 'dossier_live', 1, 'dossier.research_state_updated',
                'test', NULL, '{}', ?)
        """,
        (NOW,),
    )
    conn.commit()
    DossierService(SQLiteDossierRepository(conn)).snapshot("dossier_live")


def _insert_complete_component_receipts(conn: sqlite3.Connection, root: Path) -> None:
    action_output = root / "action-output.json"
    action_output.write_text('{"status":"materialized"}\n', encoding="utf-8")
    _insert_component_receipt(
        conn,
        root,
        artifact_id="round_1",
        artifact_type="golden_investigation_round",
        payload={
            "round": 1,
            "status": "pass",
            "evidence_gain": 0.4,
            "new_evidence_ids": ["evidence_primary"],
        },
    )
    _insert_component_receipt(
        conn,
        root,
        artifact_id="operator_1",
        artifact_type="golden_operator_analysis",
        payload={
            "neutral_baseline": {"status": "pass", "evidence_ids": ["evidence_primary"]},
            "contributions": [
                {
                    "lens_id": "minimal_builder_systems_lens",
                    "status": "pass",
                    "expert_corpus_chunk_ids": ["expert_chunk_1"],
                    "evidence_ids": ["evidence_primary"],
                },
                {
                    "lens_id": "representation_ablation_lens",
                    "status": "pass",
                    "expert_corpus_chunk_ids": ["expert_chunk_2"],
                    "evidence_ids": ["evidence_secondary"],
                },
            ],
        },
    )
    for stage in ("critic", "synthesis"):
        _insert_component_receipt(
            conn,
            root,
            artifact_id=f"model_{stage}",
            artifact_type="golden_model_receipt",
            payload={
                "stage": stage,
                "status": "pass",
                "provider": "cpa_chatgpt",
                "receipt_id": f"receipt_{stage}",
            },
        )
    _insert_component_receipt(
        conn,
        root,
        artifact_id="paper_atlas_1",
        artifact_type="golden_paper_atlas",
        payload={
            "factual_node_count": 10,
            "evidence_resolved_node_count": 10,
            "factual_edge_count": 12,
            "evidence_resolved_edge_count": 12,
        },
    )
    for round_number, status in ((1, "revise"), (2, "pass")):
        _insert_component_receipt(
            conn,
            root,
            artifact_id=f"formal_{round_number}",
            artifact_type="golden_formal_review",
            payload={"round": round_number, "status": status},
        )
    _insert_component_receipt(
        conn,
        root,
        artifact_id="visual_1",
        artifact_type="golden_visual_review",
        payload={"round": 1, "status": "pass", "critical_blockers": []},
    )
    _insert_component_receipt(
        conn,
        root,
        artifact_id="privacy_1",
        artifact_type="golden_privacy_review",
        payload={"public_private_leak_count": 0, "critical_blockers": []},
    )
    _insert_component_receipt(
        conn,
        root,
        artifact_id="action_result_1",
        artifact_type="golden_research_action",
        payload={
            "id": "action_1",
            "status": "completed",
            "action_type": "adopt_system_method",
            "artifacts": [
                {"path": str(action_output), "content_sha256": _sha256(action_output)}
            ],
            "evidence_ids": ["evidence_primary"],
        },
    )
    _insert_component_receipt(
        conn,
        root,
        artifact_id="experiment_result_1",
        artifact_type="golden_experiment_result",
        payload={
            "id": "experiment_1",
            "status": "measured",
            "measurement_class": "research_outcome",
            "run_id": "golden_live_run",
            "topic_id": "topic_autoresearch",
            "baseline": {"name": "document_grounding_yield", "value": 0.61},
            "metric": {"name": "document_grounding_yield", "value": 0.74},
            "decision": "keep",
            "evidence_ids": ["evidence_primary"],
        },
    )
    package_manifest = build_golden_dossier_manifest(
        conn,
        case_id="kernel_design_autoresearch",
        dossier_id="dossier_live",
        golden_run_id="golden_live_run",
    )
    package = render_golden_artifact_package(
        package_manifest,
        output_dir=root / "rendered-views",
    )
    for view, rendered in package["views"].items():
        output = Path(rendered["path"])
        _insert_component_receipt(
            conn,
            root,
            artifact_id=f"output_receipt_{view}",
            artifact_type="golden_output_view",
            payload={
                "view": view,
                "artifact_path": str(output),
                "content_sha256": _sha256(output),
                "privacy_scope": "private",
            },
        )


def _rewrite_output_receipt(
    conn: sqlite3.Connection,
    *,
    view: str,
    body: str,
    privacy_scope: str = "private",
) -> None:
    artifact_id = f"output_receipt_{view}"
    row = conn.execute("SELECT uri FROM artifacts WHERE id=?", (artifact_id,)).fetchone()
    assert row is not None
    receipt_path = Path(str(row[0]))
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    output_path = Path(receipt["payload"]["artifact_path"])
    output_path.write_text(body, encoding="utf-8")
    receipt["payload"]["content_sha256"] = _sha256(output_path)
    receipt["payload"]["privacy_scope"] = privacy_scope
    receipt.pop("integrity", None)
    key = os.environ["GETINFO_HARNESS_INTEGRITY_KEY"].encode("utf-8")
    receipt["integrity"] = {
        "algorithm": "hmac-sha256",
        "signature": hmac.new(
            key,
            json.dumps(
                receipt,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8"),
            hashlib.sha256,
        ).hexdigest(),
    }
    receipt_path.write_text(
        json.dumps(receipt, ensure_ascii=False, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    conn.execute(
        "UPDATE artifacts SET content_sha256=?, size_bytes=? WHERE id=?",
        (_sha256(receipt_path), receipt_path.stat().st_size, artifact_id),
    )


def _complete_live_research_state(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        INSERT INTO source_documents
          (id, normalized_event_id, raw_event_id, source_url, title, source_type,
           privacy_scope, license_status, extraction_method, original_artifact_id,
           original_path, raw_json, created_at, updated_at)
        VALUES ('doc_secondary', NULL, NULL, 'https://example.test/secondary', 'Independent analysis',
                'community', 'public', 'private_review_required', 'fixture', NULL,
                NULL, ?, ?, ?)
        """,
        (json.dumps({"provenance": {"source_family": "independent_research"}}), NOW, NOW),
    )
    text = "Independent grounded analysis. " * 20
    conn.execute(
        """
        INSERT INTO document_chunks
          (id, document_id, chunk_index, block_ids_json, text, char_count,
           content_hash, raw_json, created_at)
        VALUES ('chunk_secondary', 'doc_secondary', 0, '[]', ?, ?, 'hash-secondary', '{}', ?)
        """,
        (text, len(text), NOW),
    )
    conn.execute(
        """
        INSERT INTO dossier_evidence
          (id, dossier_id, evidence_id, evidence_type, ref_type, ref_id,
           source_document_id, document_chunk_id, relation_type, claim_type,
           confidence, privacy_scope, position, added_at, raw_json)
        VALUES ('de_evidence_secondary', 'dossier_live', 'evidence_secondary', 'document',
                'source_document', 'doc_secondary', 'doc_secondary', NULL, 'supports',
                'fact', 0.85, 'public', 2, ?, '{}')
        """,
        (NOW,),
    )
    for index in (2, 3):
        conn.execute(
            """
            INSERT INTO dossier_hypotheses
              (id, dossier_id, question_id, title, statement, status, confidence,
               falsification_criteria, evidence_ids_json, version, created_at, updated_at, raw_json)
            VALUES (?, 'dossier_live', 'question_2', ?, ?, 'active', 0.65, ?, ?, 1, ?, ?, '{}')
            """,
            (
                f"hypothesis_{index}",
                f"Hypothesis {index}",
                f"Falsifiable transfer claim {index}.",
                f"Measured condition {index} does not improve over baseline.",
                json.dumps(["evidence_primary", "evidence_secondary"]),
                NOW,
                NOW,
            ),
        )
    for index, lens_id in ((1, "minimal_builder_systems_lens"), (2, "representation_ablation_lens")):
        conn.execute(
            """
            INSERT INTO expert_corpus_documents
              (id, lens_id, source_person_id, source_id, source_url, document_type,
               trust_tier, title, abstract_or_summary, text_chunk_ref,
               citation_metadata_json, raw_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, 'paper', 'primary', ?, ?, ?, '{}', '{}', ?, ?)
            """,
            (
                f"expert_doc_{index}",
                lens_id,
                f"person_{index}",
                f"source_{index}",
                f"https://expert{index}.example.test/source",
                f"Expert source {index}",
                "Grounded expert corpus source.",
                f"expert_chunk_{index}",
                NOW,
                NOW,
            ),
        )


def test_live_manifest_uses_only_persisted_grounded_and_measured_records() -> None:
    conn = _database()
    _seed_dossier(conn)

    manifest = build_golden_dossier_manifest(
        conn,
        case_id="kernel_design_autoresearch",
        dossier_id="dossier_live",
    )

    assert manifest["mode"] == "live"
    assert manifest["manifest_origin"] == "persisted_runtime"
    assert manifest["build_receipt"]["status"] == "pass"
    assert manifest["dossier_snapshot"] == {
        "id": manifest["dossier_snapshot"]["id"],
        "version": 1,
        "content_sha256": _latest_snapshot_sha256(conn),
    }
    evidence_by_document = {row["document_id"]: row for row in manifest["evidence"]}
    assert evidence_by_document["doc_primary"]["source_family"] == "official_code"
    assert evidence_by_document["doc_primary"]["full_text_status"] == "readable"
    assert evidence_by_document["doc_orphan"]["source_family"] == "paper"
    assert evidence_by_document["doc_orphan"]["full_text_status"] == "metadata"
    assert max(row["depth"] for row in manifest["questions"]) == 2
    assert manifest["experiments"] == []
    assert manifest["research_actions"] == []
    assert manifest["runtime_diagnostics"] == {
        "topic_id": "topic_autoresearch",
        "measured_experiment_count": 0,
        "completed_action_count": 1,
        "acceptance_source": "same_run_verified_receipts_only",
    }
    assert manifest["paper_atlas"] == {
        "factual_node_count": 0,
        "evidence_resolved_node_count": 0,
        "factual_edge_count": 0,
        "evidence_resolved_edge_count": 0,
    }
    assert manifest["reviews"] == {"formal": [], "visual": []}


def test_live_manifest_missing_dossier_is_a_precise_build_blocker() -> None:
    conn = _database()

    manifest = build_golden_dossier_manifest(
        conn,
        case_id="kernel_design_autoresearch",
        dossier_id="missing",
    )

    assert manifest["mode"] == "live"
    assert manifest["manifest_origin"] == "persisted_runtime"
    assert manifest["dossier_id"] == "missing"
    assert manifest["build_receipt"] == {
        "status": "blocked",
        "blockers": ["dossier_not_found"],
    }


def test_live_manifest_requires_an_immutable_dossier_snapshot() -> None:
    conn = _database()
    _seed_dossier(conn)
    conn.execute("DELETE FROM dossier_snapshots WHERE dossier_id='dossier_live'")
    conn.commit()

    manifest = build_golden_dossier_manifest(
        conn,
        case_id="kernel_design_autoresearch",
        dossier_id="dossier_live",
    )

    assert manifest["build_receipt"] == {
        "status": "blocked",
        "blockers": ["immutable_dossier_snapshot_missing"],
    }


def test_explicit_dossier_id_must_be_bound_to_the_requested_golden_case() -> None:
    conn = _database()
    _seed_dossier(conn)
    conn.execute(
        "UPDATE research_dossiers SET raw_json=? WHERE id='dossier_live'",
        (json.dumps({"golden_case_id": "world_labs_trajectory"}),),
    )
    conn.commit()

    manifest = build_golden_dossier_manifest(
        conn,
        case_id="kernel_design_autoresearch",
        dossier_id="dossier_live",
    )

    assert manifest["build_receipt"] == {
        "status": "blocked",
        "blockers": ["dossier_case_binding_missing_or_mismatch"],
    }


def test_live_manifest_extracts_snapshot_bound_verified_component_receipts(tmp_path: Path) -> None:
    conn = _database()
    _seed_dossier(conn)
    _complete_live_research_state(conn)
    _refresh_snapshot(conn)
    _insert_complete_component_receipts(conn, tmp_path)
    conn.commit()

    manifest = build_golden_dossier_manifest(
        conn,
        case_id="kernel_design_autoresearch",
        dossier_id="dossier_live",
        golden_run_id="golden_live_run",
    )

    assert manifest["build_receipt"] == {"status": "pass", "blockers": []}
    assert manifest["investigation_rounds"][0]["new_evidence_ids"] == ["evidence_primary"]
    assert manifest["operator_analysis"]["neutral_baseline"]["status"] == "pass"
    assert {row["stage"] for row in manifest["model_runs"]} == {"critic", "synthesis"}
    assert manifest["paper_atlas"]["evidence_resolved_node_count"] == 10
    assert len(manifest["reviews"]["formal"]) == 2
    assert manifest["reviews"]["visual"][0]["status"] == "pass"
    assert manifest["privacy_review"] == {
        "public_private_leak_count": 0,
        "critical_blockers": [],
        "verified": True,
    }
    output_views = manifest["outputs"]["views"]
    assert set(output_views) == {"dashboard", "html", "markdown", "studyos"}
    assert all(row["verified"] is True for row in output_views.values())
    assert len(set(manifest["outputs"]["semantic_hashes"].values())) == 1


def test_live_manifest_blocks_a_corrupted_current_snapshot_component_receipt(tmp_path: Path) -> None:
    conn = _database()
    _seed_dossier(conn)
    _insert_component_receipt(
        conn,
        tmp_path,
        artifact_id="corrupted_privacy_receipt",
        artifact_type="golden_privacy_review",
        payload={"public_private_leak_count": 0, "critical_blockers": []},
        content_sha256="not-the-real-hash",
    )
    conn.commit()

    manifest = build_golden_dossier_manifest(
        conn,
        case_id="kernel_design_autoresearch",
        dossier_id="dossier_live",
        golden_run_id="golden_live_run",
    )

    assert manifest["build_receipt"] == {
        "status": "blocked",
        "blockers": ["component_artifact_unverified:corrupted_privacy_receipt"],
    }


def test_live_manifest_rejects_unsigned_component_receipt_even_with_matching_hash(
    tmp_path: Path,
) -> None:
    conn = _database()
    _seed_dossier(conn)
    receipt = {
        "schemaVersion": 1,
        "artifact_type": "golden_model_receipt",
        "producer": "getinfo.golden_runtime.v1",
        "dossier_id": "dossier_live",
        "case_id": "kernel_design_autoresearch",
        "dossier_snapshot_sha256": _latest_snapshot_sha256(conn),
        "run_id": "golden_live_run",
        "payload": {
            "stage": "critic",
            "status": "pass",
            "provider": "forged",
            "receipt_id": "forged-receipt",
        },
    }
    path = tmp_path / "unsigned-model-receipt.json"
    path.write_text(json.dumps(receipt, sort_keys=True) + "\n", encoding="utf-8")
    conn.execute(
        """
        INSERT INTO artifacts
          (id, run_id, raw_event_id, artifact_type, uri, content_sha256,
           media_type, size_bytes, created_at, raw_json)
        VALUES ('forged_model_receipt', 'golden_live_run', NULL,
                'golden_model_receipt', ?, ?, 'application/json', ?, ?, ?)
        """,
        (
            str(path),
            _sha256(path),
            path.stat().st_size,
            NOW,
            json.dumps({"producer": "golden_runtime"}),
        ),
    )
    conn.commit()

    manifest = build_golden_dossier_manifest(
        conn,
        case_id="kernel_design_autoresearch",
        dossier_id="dossier_live",
        golden_run_id="golden_live_run",
    )

    assert manifest["model_runs"] == []
    assert manifest["build_receipt"] == {
        "status": "blocked",
        "blockers": ["component_integrity_unverified:forged_model_receipt"],
    }


def test_complete_persisted_runtime_can_earn_live_acceptance(tmp_path: Path) -> None:
    conn = _database()
    _seed_dossier(conn)
    _complete_live_research_state(conn)
    _refresh_snapshot(conn)
    _insert_complete_component_receipts(conn, tmp_path)
    conn.commit()

    manifest, evaluation = evaluate_persisted_golden_dossier(
        conn,
        case_id="kernel_design_autoresearch",
        dossier_id="dossier_live",
        golden_run_id="golden_live_run",
        case=load_golden_dossier_cases(ROOT / "config" / "golden-dossiers.yaml")[
            "kernel_design_autoresearch"
        ],
    )

    assert manifest["build_receipt"] == {"status": "pass", "blockers": []}
    assert evaluation.status == "pass"
    assert evaluation.live_acceptance is True
    assert evaluation.blockers == ()


def test_live_builder_rejects_a_stale_snapshot_after_dossier_mutation() -> None:
    conn = _database()
    _seed_dossier(conn)
    conn.execute(
        "UPDATE research_dossiers SET version=version+1, updated_at=? WHERE id='dossier_live'",
        (NOW,),
    )
    conn.commit()

    manifest = build_golden_dossier_manifest(
        conn,
        case_id="kernel_design_autoresearch",
        dossier_id="dossier_live",
        golden_run_id="golden_live_run",
    )

    assert "current_dossier_snapshot_missing" in manifest["build_receipt"]["blockers"]


def test_live_builder_rejects_a_snapshot_with_a_false_content_hash() -> None:
    conn = _database()
    _seed_dossier(conn)
    conn.execute(
        "UPDATE dossier_snapshots SET content_sha256='forged-hash' WHERE dossier_id='dossier_live'"
    )
    conn.commit()

    manifest = build_golden_dossier_manifest(
        conn,
        case_id="kernel_design_autoresearch",
        dossier_id="dossier_live",
        golden_run_id="golden_live_run",
    )

    assert "dossier_snapshot_hash_mismatch" in manifest["build_receipt"]["blockers"]


def test_live_builder_reads_questions_from_the_frozen_snapshot() -> None:
    conn = _database()
    _seed_dossier(conn)
    conn.execute("UPDATE dossier_questions SET depth=99 WHERE id='question_2'")
    conn.commit()

    manifest = build_golden_dossier_manifest(
        conn,
        case_id="kernel_design_autoresearch",
        dossier_id="dossier_live",
    )

    assert max(item["depth"] for item in manifest["questions"]) == 2


def test_live_builder_freezes_source_readability_and_rejects_post_snapshot_mutation() -> None:
    conn = _database()
    _seed_dossier(conn)
    before = build_golden_dossier_manifest(
        conn,
        case_id="kernel_design_autoresearch",
        dossier_id="dossier_live",
    )
    primary_before = next(
        item for item in before["evidence"] if item["id"] == "evidence_primary"
    )
    conn.execute(
        """
        UPDATE document_chunks
        SET text='mutated', char_count=7, content_hash='mutated'
        WHERE id='chunk_primary'
        """
    )
    conn.commit()

    after = build_golden_dossier_manifest(
        conn,
        case_id="kernel_design_autoresearch",
        dossier_id="dossier_live",
    )
    primary_after = next(
        item for item in after["evidence"] if item["id"] == "evidence_primary"
    )

    assert primary_after["full_text_status"] == primary_before["full_text_status"]
    assert primary_after["full_text_char_count"] == primary_before["full_text_char_count"]
    assert (
        "snapshot_evidence_content_changed:evidence_primary"
        in after["build_receipt"]["blockers"]
    )


def test_live_builder_never_combines_component_receipts_from_different_runs(tmp_path: Path) -> None:
    conn = _database()
    _seed_dossier(conn)
    _insert_component_receipt(
        conn,
        tmp_path,
        artifact_id="round_run_a",
        artifact_type="golden_investigation_round",
        run_id="run_a",
        payload={"round": 1, "status": "pass", "evidence_gain": 0.4, "new_evidence_ids": ["evidence_primary"]},
    )
    _insert_component_receipt(
        conn,
        tmp_path,
        artifact_id="operator_run_b",
        artifact_type="golden_operator_analysis",
        run_id="run_b",
        payload={
            "neutral_baseline": {"status": "pass", "evidence_ids": ["evidence_primary"]},
            "contributions": [],
        },
    )
    conn.commit()

    manifest = build_golden_dossier_manifest(
        conn,
        case_id="kernel_design_autoresearch",
        dossier_id="dossier_live",
        golden_run_id="run_a",
    )

    assert len(manifest["investigation_rounds"]) == 1
    assert "operator_analysis" not in manifest


def test_live_output_parity_is_computed_from_actual_output_content(tmp_path: Path) -> None:
    conn = _database()
    _seed_dossier(conn)
    _complete_live_research_state(conn)
    _refresh_snapshot(conn)
    _insert_complete_component_receipts(conn, tmp_path)
    divergent = json.dumps(
        {"selected_item_ids": ["different"], "source_ids": [], "claims": ["different"]},
        sort_keys=True,
    )
    _rewrite_output_receipt(
        conn,
        view="html",
        body=f"divergent html\n<!-- getinfo-semantic-projection\n{divergent}\n-->\n",
    )
    conn.commit()

    _, evaluation = evaluate_persisted_golden_dossier(
        conn,
        case_id="kernel_design_autoresearch",
        dossier_id="dossier_live",
        golden_run_id="golden_live_run",
        case=load_golden_dossier_cases(ROOT / "config" / "golden-dossiers.yaml")[
            "kernel_design_autoresearch"
        ],
    )

    assert evaluation.live_acceptance is False
    assert "output_semantic_parity_failed" in evaluation.blockers


def test_live_output_with_correct_marker_but_wrong_visible_body_fails_parity(
    tmp_path: Path,
) -> None:
    conn = _database()
    _seed_dossier(conn)
    _complete_live_research_state(conn)
    _refresh_snapshot(conn)
    _insert_complete_component_receipts(conn, tmp_path)
    receipt_row = conn.execute(
        "SELECT uri FROM artifacts WHERE id='output_receipt_html'"
    ).fetchone()
    receipt = json.loads(Path(receipt_row["uri"]).read_text(encoding="utf-8"))
    output_path = Path(receipt["payload"]["artifact_path"])
    original = output_path.read_text(encoding="utf-8")
    marker = original[original.index("<!-- getinfo-semantic-projection") :]
    _rewrite_output_receipt(
        conn,
        view="html",
        body=f"<html><body><main>Incorrect visible research content.</main>{marker}",
    )
    conn.commit()

    _, evaluation = evaluate_persisted_golden_dossier(
        conn,
        case_id="kernel_design_autoresearch",
        dossier_id="dossier_live",
        golden_run_id="golden_live_run",
        case=load_golden_dossier_cases(ROOT / "config" / "golden-dossiers.yaml")[
            "kernel_design_autoresearch"
        ],
    )

    assert evaluation.live_acceptance is False
    assert "output_semantic_parity_failed" in evaluation.blockers


def test_public_output_secret_is_detected_from_actual_bytes(tmp_path: Path) -> None:
    conn = _database()
    _seed_dossier(conn)
    _complete_live_research_state(conn)
    _refresh_snapshot(conn)
    _insert_complete_component_receipts(conn, tmp_path)
    projection = json.dumps(
        {
            "selected_item_ids": ["candidate_autoresearch"],
            "source_ids": ["evidence_primary", "evidence_secondary"],
            "claims": ["Measured-loop method transfer"],
        },
        sort_keys=True,
    )
    _rewrite_output_receipt(
        conn,
        view="html",
        body=f"API_KEY=super-secret-value-123456\n<!-- getinfo-semantic-projection\n{projection}\n-->\n",
        privacy_scope="public",
    )
    conn.commit()

    manifest, evaluation = evaluate_persisted_golden_dossier(
        conn,
        case_id="kernel_design_autoresearch",
        dossier_id="dossier_live",
        golden_run_id="golden_live_run",
        case=load_golden_dossier_cases(ROOT / "config" / "golden-dossiers.yaml")[
            "kernel_design_autoresearch"
        ],
    )

    assert manifest["privacy_review"]["verified"] is False
    assert evaluation.live_acceptance is False
    assert "critical_privacy_blockers_present" in evaluation.blockers


def test_live_builder_rejects_a_missing_materialized_action_artifact(tmp_path: Path) -> None:
    conn = _database()
    _seed_dossier(conn)
    _complete_live_research_state(conn)
    _refresh_snapshot(conn)
    _insert_complete_component_receipts(conn, tmp_path)
    (tmp_path / "action-output.json").unlink()
    conn.commit()

    manifest = build_golden_dossier_manifest(
        conn,
        case_id="kernel_design_autoresearch",
        dossier_id="dossier_live",
        golden_run_id="golden_live_run",
    )

    assert "component_artifact_unverified:action_result_1" in manifest["build_receipt"]["blockers"]


def test_live_builder_rejects_unresolved_operator_evidence(tmp_path: Path) -> None:
    conn = _database()
    _seed_dossier(conn)
    _insert_component_receipt(
        conn,
        tmp_path,
        artifact_id="operator_bad_evidence",
        artifact_type="golden_operator_analysis",
        payload={
            "neutral_baseline": {"status": "pass", "evidence_ids": ["evidence_missing"]},
            "contributions": [
                {
                    "lens_id": "minimal_builder_systems_lens",
                    "status": "pass",
                    "expert_corpus_chunk_ids": ["expert_chunk_missing"],
                    "evidence_ids": ["evidence_missing"],
                }
            ],
        },
    )
    conn.commit()

    manifest = build_golden_dossier_manifest(
        conn,
        case_id="kernel_design_autoresearch",
        dossier_id="dossier_live",
        golden_run_id="golden_live_run",
    )

    blockers = manifest["build_receipt"]["blockers"]
    assert "unresolved_evidence_reference:operator_analysis:evidence_missing" in blockers
    assert "unresolved_expert_corpus_chunk:expert_chunk_missing" in blockers
