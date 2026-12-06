from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import pytest

from getinfo.dossiers.golden_benchmark import _merge_verified_component_receipts
from getinfo.dossiers.golden_runtime import _materialize_experiment_receipts
from getinfo.dossiers.topic_sync import sync_topic_to_dossier
from getinfo.experiments.verified_external_import import (
    persist_verified_hotpotqa_import,
    project_verified_external_sources_to_topic,
    verify_hotpotqa_external_bundle,
    verify_persisted_hotpotqa_import,
)
from getinfo.intelligence.experiment_context import experiment_result_context_for_topic
from getinfo.storage.sqlite_capsule import init_sqlite


def _write_json(path: Path, payload: object) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_jsonl(path: Path, rows: list[dict[str, object]]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows),
        encoding="utf-8",
    )
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _fixture_bundle(root: Path, *, gold_id_field: str = "task_id") -> Path:
    workload_ids = [f"task-{index:02d}" for index in range(50)]
    request_sha = "6" * 64
    direct_rows = [
        {
            "task_id": task_id,
            "variant": "direct",
            "status": "completed",
            "model_calls": 1,
            "provider_attempts": 1,
            "answer": "direct",
        }
        for task_id in workload_ids
    ]
    react_rows = [
        {
            "task_id": task_id,
            "variant": "react",
            "status": "completed",
            "model_calls": 2,
            "provider_attempts": 2,
            "answer": "react",
        }
        for task_id in workload_ids
    ]
    direct_path = root / "run/evaluation/execution/direct.jsonl"
    react_path = root / "run/evaluation/execution/react.jsonl"
    direct_sha = _write_jsonl(direct_path, direct_rows)
    react_sha = _write_jsonl(react_path, react_rows)
    _write_jsonl(
        root / "run/evaluation/benchmark/gold.jsonl",
        [{gold_id_field: task_id, "answer": "gold"} for task_id in workload_ids],
    )
    execution = {
        "schema_version": 2,
        "status": "completed",
        "experiment_type": "hotpotqa_direct_vs_capped_react",
        "request_id": "hotpotqa-request-fixture",
        "request_sha256": request_sha,
        "hypothesis_id": "hypothesis-hotpotqa-react-v1",
        "hypothesis_statement": "Bounded ReAct improves paired HotpotQA answer quality.",
        "topic_id": "agent-systems-react",
        "workload_ids": workload_ids,
        "gold_read_during_execution": False,
        "model_route": {
            "provider": "cpa_chatgpt",
            "model": "gpt-5.6-sol",
            "reasoning_effort": "xhigh",
            "api_style": "responses",
        },
        "usage": {
            "model_calls": 150,
            "provider_attempts": 150,
            "input_tokens": 1000,
            "output_tokens": 500,
            "usage_telemetry_complete": True,
        },
        "artifacts": {
            "direct": {"file": "direct.jsonl", "record_count": 50, "sha256": direct_sha},
            "react": {"file": "react.jsonl", "record_count": 50, "sha256": react_sha},
        },
    }
    execution_path = root / "run/evaluation/execution/manifest.json"
    execution_sha = _write_json(execution_path, execution)
    result = {
        "schema_version": 1,
        "status": "measured",
        "experiment_type": "hotpotqa_direct_vs_capped_react",
        "request_id": "hotpotqa-request-fixture",
        "request_sha256": request_sha,
        "execution_sha256": execution_sha,
        "evaluator_sha256": "3" * 64,
        "hypothesis_id": execution["hypothesis_id"],
        "hypothesis_statement": execution["hypothesis_statement"],
        "topic_id": "agent-systems-react",
        "falsification_rule": "react_answer_f1_delta<=0 or react_exact_match_delta<=0",
        "falsified": True,
        "workload_ids": workload_ids,
        "metrics": {
            "direct_answer_f1": 0.82,
            "react_answer_f1": 0.64,
            "react_answer_f1_delta": -0.18,
            "direct_exact_match": 0.58,
            "react_exact_match": 0.38,
            "react_exact_match_delta": -0.20,
        },
        "paired_bootstrap_95_ci": {
            "answer_f1_delta": {"lower": -0.27, "upper": -0.10},
            "exact_match_delta": {"lower": -0.32, "upper": -0.10},
            "resample_count": 10000,
            "seed": 20260824,
        },
    }
    result_path = root / "run/evaluation/evaluation/result.json"
    result_sha = _write_json(result_path, result)
    provider_events = {
        "schema_version": 1,
        "artifact_kind": "hotpotqa_provider_gateway_events",
        "authority_id": "authority-fixture",
        "expected_model": "gpt-5.6-sol",
        "experiment_request_id": "hotpotqa-request-fixture",
        "experiment_request_sha256": request_sha,
        "call_count": 150,
        "os_isolation_attested": True,
        "events": [
            {
                "gateway_call_id": f"call-{index:03d}",
                "model": "gpt-5.6-sol",
                "http_status": 200,
                "experiment_request_sha256": request_sha,
            }
            for index in range(150)
        ],
    }
    provider_path = root / "run/authority/provider-events.json"
    provider_sha = _write_json(provider_path, provider_events)
    prediction_receipt = {
        "schema_version": 2,
        "receipt_type": "hotpotqa_phase_authority",
        "phase": "prediction_without_gold",
        "state": "completed",
        "trust_class": "production_root",
        "request_id": "external-request-fixture",
        "request_sha256": "2" * 64,
        "result_artifact_sha256": execution_sha,
        "provider_attestation_sha256": "a" * 64,
        "integrity": {
            "algorithm": "hmac-sha256",
            "authority_id": "authority-fixture",
            "signature": "b" * 64,
        },
    }
    evaluation_receipt = {
        "schema_version": 2,
        "receipt_type": "hotpotqa_phase_authority",
        "phase": "evaluation_without_model_provider",
        "state": "completed",
        "trust_class": "production_root",
        "request_id": "external-request-fixture",
        "request_sha256": "2" * 64,
        "result_artifact_sha256": result_sha,
        "provider_attestation_sha256": None,
        "integrity": {
            "algorithm": "hmac-sha256",
            "authority_id": "authority-fixture",
            "signature": "c" * 64,
        },
    }
    prediction_path = root / "authority/prediction.json"
    evaluation_authority_path = root / "authority/evaluation.json"
    prediction_sha = _write_json(prediction_path, prediction_receipt)
    evaluation_authority_sha = _write_json(evaluation_authority_path, evaluation_receipt)
    transfer = {
        "schema_version": "hotpotqa-prediction-transfer/v1",
        "request_id": "external-request-fixture",
        "execution_manifest_sha256": execution_sha,
        "prediction_authority_receipt_sha256": prediction_sha,
        "transferred_artifacts": [
            {"path": "execution/direct.jsonl", "sha256": direct_sha},
            {"path": "execution/react.jsonl", "sha256": react_sha},
            {"path": "execution/manifest.json", "sha256": execution_sha},
        ],
    }
    transfer_path = root / "run/authority/prediction-transfer.json"
    transfer_sha = _write_json(transfer_path, transfer)
    physical = {
        "schema_version": 4,
        "authority_id": "authority-fixture",
        "authority_trust_class": "production_root",
        "request_id": "external-request-fixture",
        "execution_sha256": execution_sha,
        "evaluation_sha256": result_sha,
        "prediction_authority_sha256": prediction_sha,
        "evaluation_authority_sha256": evaluation_authority_sha,
        "provider_attestation_sha256": "a" * 64,
    }
    artifacts = [
        (execution_path, "/remote/evaluation/execution/manifest.json"),
        (direct_path, "/remote/evaluation/execution/direct.jsonl"),
        (react_path, "/remote/evaluation/execution/react.jsonl"),
        (result_path, "/remote/evaluation/evaluation/result.json"),
        (provider_path, "/remote/authority/provider-events.json"),
        (prediction_path, "/remote/prediction-authority.json"),
        (evaluation_authority_path, "/remote/evaluation-authority.json"),
        (transfer_path, "/remote/authority/prediction-transfer.json"),
    ]
    imported = {
        "run_id": "external-hotpotqa-fixture",
        "status": "measured",
        "measurement_complete": True,
        "failure": None,
        "baseline_exit_status": 0,
        "candidate_exit_status": 0,
        "execution_manifest_sha256": "d" * 64,
        "blueprint": {
            "dossier_id": "dossier-shunyu-yao-agent-systems",
            "source_snapshot_id": "agent-systems-react:fixture",
            "source_snapshot_sha256": request_sha,
            "hypothesis_id": execution["hypothesis_id"],
            "hypothesis_statement": execution["hypothesis_statement"],
            "falsification_rule": result["falsification_rule"],
            "tier": "benchmark",
            "evidence_ids": ["expert_source"],
            "dataset": {"name": "Frozen HotpotQA", "workload_ids": workload_ids},
        },
        "runner_receipt": {
            "provider": "cpa_chatgpt",
            "route": "external",
            "adapter_name": "hotpotqa-cpa-responses-v1",
            "physical_execution_id": json.dumps(physical, sort_keys=True),
        },
        "artifacts": [
            {
                "location": remote,
                "content_sha256": hashlib.sha256(local.read_bytes()).hexdigest(),
                "size_bytes": local.stat().st_size,
                "media_type": "application/json",
                "producer_run_id": "external-hotpotqa-fixture",
            }
            for local, remote in artifacts
        ],
    }
    _write_json(root / "operator/imported-run.json", imported)
    return root


def _database(path: Path) -> tuple[sqlite3.Connection, dict[str, object]]:
    db_path = init_sqlite(path)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    now = "2026-08-24T00:00:00Z"
    conn.execute(
        """
        INSERT INTO research_topics
          (id, title, status, priority, main_window_days, deep_window_days,
           extended_window_days, raw_json, created_at, updated_at)
        VALUES ('topic_agent_systems', 'Agent Systems', 'active', 'p0', 30, 90,
                150, '{}', ?, ?)
        """,
        (now, now),
    )
    url = "https://arxiv.org/abs/2210.03629"
    conn.execute(
        """
        INSERT INTO expert_corpus_documents
          (id, lens_id, source_person_id, source_id, source_url, document_type,
           trust_tier, title, abstract_or_summary, text_chunk_ref,
           citation_metadata_json, raw_json, created_at, updated_at)
        VALUES ('expert_source', 'agent_trajectory_react_lens', 'person_shunyu_yao',
                'react-paper', ?, 'paper', 'primary', 'ReAct', 'ReAct paper', NULL,
                '{}', '{}', ?, ?)
        """,
        (url, now, now),
    )
    conn.execute(
        """
        INSERT INTO source_documents
          (id, normalized_event_id, raw_event_id, source_url, title, source_type,
           privacy_scope, license_status, extraction_method, original_artifact_id,
           original_path, raw_json, created_at, updated_at)
        VALUES ('doc_react', 'norm_react', NULL, ?, 'ReAct', 'paper', 'public',
                'metadata_only', 'fixture', NULL, NULL, '{}', ?, ?)
        """,
        (url, now, now),
    )
    conn.execute(
        """
        INSERT INTO document_chunks
          (id, document_id, chunk_index, block_ids_json, text, char_count,
           content_hash, raw_json, created_at)
        VALUES ('chunk_react', 'doc_react', 0, '[]', 'ReAct evidence', 14,
                'hash-react', '{}', ?)
        """,
        (now,),
    )
    conn.execute(
        """
        INSERT INTO topic_evidence
          (id, topic_id, evidence_type, ref_id, source_id, evidence_url, strength,
           layer, privacy_level, observed_at, raw_json)
        VALUES ('topic_react', 'topic_agent_systems', 'normalized_event', 'norm_react', NULL,
                ?, 95, 'fact', 'public', ?, '{}')
        """,
        (url, now),
    )
    conn.commit()
    sync = sync_topic_to_dossier(
        conn,
        topic_id="topic_agent_systems",
        run_id="contract-run",
    )
    return conn, sync


def test_verified_external_hotpotqa_import_persists_a_failed_research_outcome(
    tmp_path: Path,
) -> None:
    bundle = _fixture_bundle(tmp_path / "bundle")
    verified = verify_hotpotqa_external_bundle(bundle)
    conn, sync = _database(tmp_path / "runtime.sqlite")
    evidence_ids = [
        row[0]
        for row in conn.execute(
            "SELECT evidence_id FROM dossier_evidence WHERE dossier_id=?",
            (sync["dossier_id"],),
        ).fetchall()
    ]

    result = persist_verified_hotpotqa_import(
        conn,
        verified=verified,
        topic_id="topic_agent_systems",
        contract_run_id="contract-run",
        dossier_id=str(sync["dossier_id"]),
        dossier_snapshot_id=str(sync["snapshot_id"]),
        dossier_snapshot_sha256=str(sync["snapshot_sha256"]),
        evidence_map={"expert_source": evidence_ids},
    )

    assert result["status"] == "pass"
    assert result["decision_type"] == "revert_recommended"
    assert result["measurement_class"] == "research_outcome"
    assert verify_persisted_hotpotqa_import(conn, result["experiment_run_id"])["status"] == "pass"
    context = experiment_result_context_for_topic(
        conn,
        run_id="contract-run",
        topic_id="topic_agent_systems",
    )
    assert context["counts"]["research_outcome"] == 1
    assert context["counts"]["failed_or_blocked"] == 1
    assert context["research_outcomes"][0]["metric"]["baseline_score"] == 0.82
    assert context["research_outcomes"][0]["metric"]["candidate_score"] == 0.64
    conn.close()


def test_verified_external_hotpotqa_accepts_native_gold_id_field(
    tmp_path: Path,
) -> None:
    bundle = _fixture_bundle(tmp_path / "bundle", gold_id_field="id")

    verified = verify_hotpotqa_external_bundle(bundle)

    assert len(verified.workload_ids) == 50
    assert verified.workload_ids[0] == "task-00"


def test_verified_external_sources_project_to_topic_idempotently(
    tmp_path: Path,
) -> None:
    bundle = _fixture_bundle(tmp_path / "bundle")
    verified = verify_hotpotqa_external_bundle(bundle)
    conn, _ = _database(tmp_path / "runtime.sqlite")

    first = project_verified_external_sources_to_topic(
        conn,
        verified=verified,
        topic_id="topic_agent_systems",
        contract_run_id="contract-run",
    )
    second = project_verified_external_sources_to_topic(
        conn,
        verified=verified,
        topic_id="topic_agent_systems",
        contract_run_id="contract-run",
    )
    rows = conn.execute(
        """
        SELECT raw_json FROM topic_evidence
        WHERE topic_id='topic_agent_systems'
          AND evidence_type='verified_external_source_document'
        """
    ).fetchall()

    assert first == {
        "status": "pass",
        "topic_id": "topic_agent_systems",
        "contract_run_id": "contract-run",
        "source_evidence_count": 1,
        "source_document_count": 1,
        "source_chunk_count": 1,
        "projected_document_count": 1,
        "verification_manifest_sha256": verified.verification_manifest_sha256,
    }
    assert second == {**first, "projected_document_count": 0}
    assert len(rows) == 1
    raw = json.loads(str(rows[0][0]))
    assert raw["expert_corpus_document_id"] == "expert_source"
    assert raw["selected_chunk_ids"] == ["chunk_react"]
    assert raw["verification_manifest_sha256"] == verified.verification_manifest_sha256
    conn.close()


def test_verified_external_source_projection_is_atomic_when_a_source_is_missing(
    tmp_path: Path,
) -> None:
    bundle = _fixture_bundle(tmp_path / "bundle")
    verified = verify_hotpotqa_external_bundle(bundle)
    conn, _ = _database(tmp_path / "runtime.sqlite")
    conn.execute(
        "UPDATE expert_corpus_documents SET source_url='https://example.test/missing-source' "
        "WHERE id='expert_source'"
    )
    conn.commit()

    with pytest.raises(ValueError, match="has no chunked source document"):
        project_verified_external_sources_to_topic(
            conn,
            verified=verified,
            topic_id="topic_agent_systems",
            contract_run_id="contract-run",
        )

    assert conn.execute(
        "SELECT COUNT(*) FROM topic_evidence "
        "WHERE evidence_type='verified_external_source_document'"
    ).fetchone()[0] == 0
    conn.close()


def test_verified_external_hotpotqa_import_materializes_and_merges_golden_receipt(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GETINFO_HARNESS_INTEGRITY_KEY", "verified-external-test-key-32-bytes")
    bundle = _fixture_bundle(tmp_path / "bundle")
    verified = verify_hotpotqa_external_bundle(bundle)
    conn, sync = _database(tmp_path / "runtime.sqlite")
    evidence_ids = [
        str(row[0])
        for row in conn.execute(
            "SELECT evidence_id FROM dossier_evidence WHERE dossier_id=?",
            (sync["dossier_id"],),
        ).fetchall()
    ]
    imported = persist_verified_hotpotqa_import(
        conn,
        verified=verified,
        topic_id="topic_agent_systems",
        contract_run_id="contract-run",
        dossier_id=str(sync["dossier_id"]),
        dossier_snapshot_id=str(sync["snapshot_id"]),
        dossier_snapshot_sha256=str(sync["snapshot_sha256"]),
        evidence_map={"expert_source": evidence_ids},
    )

    materialized = _materialize_experiment_receipts(
        conn,
        receipt_dir=tmp_path / "golden-receipts",
        run_id="contract-run",
        case_id="shunyu_agent_systems",
        dossier_id=str(sync["dossier_id"]),
        snapshot_sha256=str(sync["snapshot_sha256"]),
        allowed_evidence_ids=set(evidence_ids),
    )
    conn.commit()
    manifest = {"evidence": [{"id": evidence_id} for evidence_id in evidence_ids]}
    blockers = _merge_verified_component_receipts(
        conn,
        manifest,
        dossier_id=str(sync["dossier_id"]),
        case_id="shunyu_agent_systems",
        snapshot_sha256=str(sync["snapshot_sha256"]),
        golden_run_id="contract-run",
        private_evidence_ids=set(),
    )

    assert imported["decision_type"] == "revert_recommended"
    assert materialized == {"eligible": 1, "receipts_written": 1, "blocked": []}
    assert blockers == []
    assert manifest["experiments"] == [
        {
            "id": verified.external_run_id,
            "status": "measured",
            "measurement_class": "research_outcome",
            "run_id": "contract-run",
            "topic_id": "topic_agent_systems",
            "baseline": {"name": "answer_f1", "value": 0.82},
            "metric": {"name": "answer_f1", "value": 0.64},
            "decision": "revert",
            "evidence_ids": evidence_ids,
            "verified": True,
        }
    ]
    conn.close()


def test_golden_receipt_rejects_a_tampered_verified_external_projection(
    tmp_path: Path,
) -> None:
    bundle = _fixture_bundle(tmp_path / "bundle")
    verified = verify_hotpotqa_external_bundle(bundle)
    conn, sync = _database(tmp_path / "runtime.sqlite")
    evidence_ids = [
        str(row[0])
        for row in conn.execute(
            "SELECT evidence_id FROM dossier_evidence WHERE dossier_id=?",
            (sync["dossier_id"],),
        ).fetchall()
    ]
    persist_verified_hotpotqa_import(
        conn,
        verified=verified,
        topic_id="topic_agent_systems",
        contract_run_id="contract-run",
        dossier_id=str(sync["dossier_id"]),
        dossier_snapshot_id=str(sync["snapshot_id"]),
        dossier_snapshot_sha256=str(sync["snapshot_sha256"]),
        evidence_map={"expert_source": evidence_ids},
    )
    row = conn.execute(
        "SELECT raw_json FROM experiment_runs WHERE id=?",
        (verified.external_run_id,),
    ).fetchone()
    raw = json.loads(str(row[0]))
    raw["verified_external_import"]["bundle_dir"] = str(tmp_path / "missing-bundle")
    conn.execute(
        "UPDATE experiment_runs SET raw_json=? WHERE id=?",
        (json.dumps(raw), verified.external_run_id),
    )
    conn.commit()

    materialized = _materialize_experiment_receipts(
        conn,
        receipt_dir=tmp_path / "golden-receipts",
        run_id="contract-run",
        case_id="shunyu_agent_systems",
        dossier_id=str(sync["dossier_id"]),
        snapshot_sha256=str(sync["snapshot_sha256"]),
        allowed_evidence_ids=set(evidence_ids),
    )

    assert materialized == {
        "eligible": 1,
        "receipts_written": 0,
        "blocked": [
            f"experiment_external_verification_failed:{verified.external_run_id}"
        ],
    }
    conn.close()


def test_verified_external_hotpotqa_import_rejects_tampered_predictions(
    tmp_path: Path,
) -> None:
    bundle = _fixture_bundle(tmp_path / "bundle")
    react_path = bundle / "run/evaluation/execution/react.jsonl"
    react_path.write_text(react_path.read_text(encoding="utf-8") + "{}\n", encoding="utf-8")

    with pytest.raises(ValueError, match="react prediction hash mismatch"):
        verify_hotpotqa_external_bundle(bundle)
