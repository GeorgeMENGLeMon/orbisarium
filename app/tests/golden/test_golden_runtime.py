from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from getinfo.dossiers.golden_runtime import finalize_golden_dossier_run
from getinfo.media.screenshot import ScreenshotResult
from getinfo.dossiers.service import DossierService
from getinfo.dossiers.sqlite_repository import SQLiteDossierRepository
from getinfo.harness.invocation_journal import (
    GovernedInvocationJournal,
    GovernedInvocationReceipt,
)
from getinfo.intelligence.expert_lens_depth_runner import run_expert_lens_depth_iteration
from getinfo.intelligence.expert_lens_depth_loop import (
    _canonical_sha256,
    _depth_non_loop_evaluation_sha256,
    _depth_state_projection_sha256,
    _loop_closure_attestation_hmac,
    evaluate_expert_lens_depth,
    write_depth_loop_evaluation,
)
from getinfo.investigation.evidence_gain import EvidenceClaim
from getinfo.investigation.loop import (
    InvestigationLoop,
    InvestigationRoundOutcome,
    InvestigationSynthesisOutcome,
)
from tests.investigation.test_investigation_loop import (
    FakeBackend,
    _contract,
    _receipt,
    _set,
    _source,
)
from tests.golden.test_golden_dossier_live_manifest import (
    _complete_live_research_state,
    _database,
    _latest_snapshot_sha256,
    _refresh_snapshot,
    _seed_dossier,
)
from tests.test_expert_lens_depth_runner import (
    TASK11_KEY,
    _profiles,
    _strong_corpus,
    _strong_debate,
    _strong_lens_output,
    _validated_loop_history,
)


ROOT = Path(__file__).resolve().parents[2]


def _point_action_at(conn, artifact_path: Path) -> None:
    row = conn.execute(
        "SELECT action_json FROM research_action_items WHERE id='action_1'"
    ).fetchone()
    payload = json.loads(str(row[0]))
    payload["outcome"]["artifact_paths"] = [str(artifact_path)]
    conn.execute(
        "UPDATE research_action_items SET action_json=? WHERE id='action_1'",
        (json.dumps(payload),),
    )
    conn.commit()


def _prepared_database(tmp_path: Path):
    conn = _database()
    _seed_dossier(conn)
    _complete_live_research_state(conn)
    conn.execute(
        """
        INSERT INTO source_documents
          (id, normalized_event_id, raw_event_id, source_url, title, source_type,
           privacy_scope, license_status, extraction_method, original_artifact_id,
           original_path, raw_json, created_at, updated_at)
        VALUES ('doc_third', NULL, NULL, 'https://code.example.test/repo', 'Independent code',
                'code_repository', 'public', 'private_review_required', 'fixture', NULL,
                NULL, ?, '2026-07-15T00:00:00Z', '2026-07-15T00:00:00Z')
        """,
        (json.dumps({"provenance": {"source_family": "code_repository"}}),),
    )
    third_text = "Independent implementation and benchmark evidence. " * 16
    conn.execute(
        """
        INSERT INTO document_chunks
          (id, document_id, chunk_index, block_ids_json, text, char_count,
           content_hash, raw_json, created_at)
        VALUES ('chunk_third', 'doc_third', 0, '[]', ?, ?, 'hash-third', '{}',
                '2026-07-15T00:00:00Z')
        """,
        (third_text, len(third_text)),
    )
    conn.execute(
        """
        INSERT INTO dossier_evidence
          (id, dossier_id, evidence_id, evidence_type, ref_type, ref_id,
           source_document_id, document_chunk_id, relation_type, claim_type,
           confidence, privacy_scope, position, added_at, raw_json)
        VALUES ('de_evidence_third', 'dossier_live', 'evidence_third', 'document',
                'source_document', 'doc_third', 'doc_third', 'chunk_third', 'supports',
                'fact', 0.85, 'public', 3, '2026-07-15T00:00:00Z', '{}')
        """
    )
    _refresh_snapshot(conn)
    action_artifact = tmp_path / "action-output.json"
    action_artifact.write_text('{"status":"materialized"}\n', encoding="utf-8")
    _point_action_at(conn, action_artifact)
    return conn


def _seed_governed_investigation_and_model_stages(
    conn,
    tmp_path: Path,
    monkeypatch,
    *,
    model_snapshot_id: str | None = None,
    model_snapshot_sha256: str | None = None,
) -> None:
    integrity_key = b"getinfo-golden-runtime-test-key!"
    monkeypatch.setenv("GETINFO_HARNESS_INTEGRITY_KEY", integrity_key.decode("utf-8"))
    primary = _source(
        "https://example.test/primary", "evidence_primary", "official_code"
    )
    secondary = _source(
        "https://example.test/secondary", "evidence_secondary", "independent_research"
    )
    third = _source(
        "https://code.example.test/repo", "evidence_third", "code_repository"
    )
    initial = _set(primary, gaps=("missing_independent_sources",))
    claim = EvidenceClaim(
        claim_id="claim_runtime_receipt",
        normalized_proposition="The method is independently grounded.",
        claim_type="fact",
        supporting_evidence_ids=("evidence_primary", "evidence_secondary", "evidence_third"),
        contradicting_evidence_ids=(),
        confidence=0.82,
        unresolved_gaps=(),
    )
    after = _set(primary, secondary, third, claims=(claim,), anchor="runtime-round")
    backend = FakeBackend(
        [
            InvestigationRoundOutcome(
                status="completed",
                evidence=after,
                critic_receipt=_receipt(
                    "critic_runtime",
                    evidence_ids=("evidence_primary", "evidence_secondary", "evidence_third"),
                ),
                next_questions=(),
                converged=True,
                tool_receipts=(),
                model_receipts=(),
                child_task_ids=(),
                cost_usd=0.2,
                wall_seconds=0.2,
            )
        ],
        InvestigationSynthesisOutcome(
            status="completed",
            receipt=_receipt(
                "synthesis_runtime",
                stage="synthesis",
                evidence_ids=("evidence_primary", "evidence_secondary", "evidence_third"),
            ),
            final_claims=(claim,),
            unresolved_gaps=(),
            summary="Grounded synthesis.",
            next_questions=(),
            child_task_ids=(),
        ),
    )
    receipt = InvestigationLoop(
        backend=backend,
        state_dir=tmp_path / "investigation-state",
        integrity_key=integrity_key,
    ).run(
        "dossier_live",
        _contract(
            dossier_id="dossier_live",
            contract_id="golden_runtime_investigation",
        ),
        initial_evidence=initial,
    )
    conn.execute(
        """
        INSERT INTO exploration_runs
          (id, run_id, task_id, topic_id, status, source_mode,
           result_raw_event_id, result_normalized_event_id, started_at, finished_at, raw_json)
        VALUES ('exploration_runtime', 'golden_live_run', 'task_runtime', 'topic_autoresearch',
                'completed', 'multi_round_provider_router', NULL, NULL,
                '2026-07-15T00:00:00Z', '2026-07-15T00:01:00Z', ?)
        """,
        (json.dumps({"investigation_receipt": receipt.to_dict()}),),
    )
    conn.execute(
        """
        INSERT INTO analysis_runs
          (id, run_id, contract_id, status, selected_topics_json,
           started_at, finished_at, raw_json)
        VALUES ('analysis_runtime', 'golden_live_run', 'daily-heavy', 'completed',
                '["topic_autoresearch"]', '2026-07-15T00:00:00Z',
                '2026-07-15T00:02:00Z', '{}')
        """
    )
    for index, (lane_id, receipt_id) in enumerate(
        (("skeptical_qa_agent", "critic_model_receipt"),
         ("synthesis_forecast_agent", "synthesis_model_receipt")),
        1,
    ):
        stage = "critic" if lane_id == "skeptical_qa_agent" else "synthesis"
        context_sha256 = str(index) * 64
        evidence_ids = ["evidence_primary", "evidence_secondary", "evidence_third"]
        candidate = {
            "evidence_ids": evidence_ids,
            "stage_result": {"summary": f"validated {stage} model stage"},
        }
        candidate_sha256 = hashlib.sha256(
            json.dumps(
                candidate,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()
        ai = {
            "status": "pass",
            "provider": "untrusted-copy-must-be-ignored",
            "model": "untrusted-copy-must-be-ignored",
            "receipt_id": "legacy-untrusted-receipt",
            "invocation_receipt_id": receipt_id,
            "context_receipt_sha256": context_sha256,
        }
        conn.execute(
            """
            INSERT INTO analysis_rounds
              (id, analysis_run_id, topic_id, lane_id, round_index, status,
               artifact_id, summary, raw_json, created_at)
            VALUES (?, 'analysis_runtime', 'topic_autoresearch', ?, 1, 'completed',
                    ?, 'validated model stage', ?, '2026-07-15T00:00:00Z')
            """,
            (
                f"analysis_round_runtime_{index}",
                lane_id,
                receipt_id,
                json.dumps({**candidate, "_ai": ai}),
            ),
        )
        snapshot = conn.execute(
            """
            SELECT id, content_sha256
            FROM dossier_snapshots
            WHERE dossier_id='dossier_live'
            ORDER BY dossier_version DESC, created_at DESC
            LIMIT 1
            """
        ).fetchone()
        GovernedInvocationJournal(
            tmp_path / "golden-run" / "governance" / "invocations.jsonl",
            integrity_key,
        ).append(
            GovernedInvocationReceipt(
                receipt_id=receipt_id,
                stage=stage,
                dossier_id="dossier_live",
                snapshot_id=model_snapshot_id or str(snapshot["id"]),
                snapshot_sha256=(
                    model_snapshot_sha256 or str(snapshot["content_sha256"])
                ),
                context_id=f"context_{index}",
                context_receipt_sha256=context_sha256,
                evidence_ids=tuple(evidence_ids),
                provider="cpa_chatgpt",
                model="gpt-high",
                model_call_id=f"model_call_{index}",
                permit_id=f"permit_{index}",
                status="completed",
                fallback_used=False,
                critic_status="pass",
                candidate_sha256=candidate_sha256,
                created_at="2026-07-15T00:00:00Z",
            )
        )
    conn.commit()


def _seed_governed_operator_analysis(
    conn,
    tmp_path: Path,
    *,
    state_run_id: str = "golden_live_run",
) -> None:
    def fake_ai_runner(**kwargs):
        agent_id = kwargs["agent_id"]
        evidence_pack = kwargs["evidence_pack"]
        if agent_id == "neutral_frontier_researcher_baseline":
            return {
                "answer_markdown": " ".join(
                    ["neutral mechanism hypothesis experiment evidence falsification"] * 120
                ),
                "key_claims": [
                    {
                        "claim": f"Measured research loop claim {index}.",
                        "evidence_ids": ["evidence_primary", "evidence_secondary"],
                    }
                    for index in range(5)
                ],
                "research_hypotheses": [
                    {"hypothesis": f"Governed operator hypothesis {index}."}
                    for index in range(3)
                ],
                "experiment_ideas": [
                    {"title": f"Neutral baseline ablation {index}"}
                    for index in range(2)
                ],
                "missing_evidence": ["negative replication"],
                "source_urls": [
                    "https://example.test/primary",
                    "https://example.test/secondary",
                ],
                "uncertainty": "medium",
                "_ai": {"status": "pass", "provider": "fake", "model": "fake-high"},
            }
        if agent_id == "expert_lens_worker":
            marker = {
                "minimal_builder_systems_lens": "builder alpha trace",
                "world_model_causal_lens": "causal beta planning",
                "representation_ablation_lens": "ablation gamma benchmark",
            }[evidence_pack["lens_packet"]["lens_id"]]
            payload = _strong_lens_output(evidence_pack, marker)
            payload["_ai"] = {"status": "pass", "provider": "fake", "model": "fake-high"}
            return payload
        payload = _strong_debate(evidence_pack)
        payload["_ai"] = {"status": "pass", "provider": "fake", "model": "fake-xhigh"}
        return payload

    seed_source_chunks = [
        {
            "chunk_id": "chunk_primary",
            "document_id": "doc_primary",
            "evidence_id": "evidence_primary",
            "source_url": "https://example.test/primary",
            "title": "Primary source",
            "text": "Grounded primary-source text. " * 20,
        },
        {
            "chunk_id": "chunk_secondary",
            "document_id": "doc_secondary",
            "evidence_id": "evidence_secondary",
            "source_url": "https://example.test/secondary",
            "title": "Independent analysis",
            "text": "Independent grounded analysis. " * 20,
        },
        {
            "chunk_id": "chunk_third",
            "document_id": "doc_third",
            "evidence_id": "evidence_third",
            "source_url": "https://code.example.test/repo",
            "title": "Independent code",
            "text": "Independent implementation and benchmark evidence. " * 16,
        },
    ]
    source_chunks = list(seed_source_chunks)
    document_specs = (
        ("doc_primary", "evidence_primary", "https://example.test/primary"),
        ("doc_secondary", "evidence_secondary", "https://example.test/secondary"),
        ("doc_third", "evidence_third", "https://code.example.test/repo"),
    )
    for index in range(3, 16):
        document_id, evidence_id, source_url = document_specs[index % len(document_specs)]
        chunk_id = f"chunk_operator_{index}"
        chunk_text = f"Governed source context {index} with method, benchmark, and failure evidence. " * 8
        conn.execute(
            """
            INSERT INTO document_chunks
              (id, document_id, chunk_index, block_ids_json, text, char_count,
               content_hash, raw_json, created_at)
            VALUES (?, ?, ?, '[]', ?, ?, ?, '{}', '2026-07-15T00:00:00Z')
            """,
            (chunk_id, document_id, index, chunk_text, len(chunk_text), f"hash-{chunk_id}"),
        )
        source_chunks.append(
            {
                "chunk_id": chunk_id,
                "document_id": document_id,
                "evidence_id": evidence_id,
                "source_url": source_url,
                "title": f"Source context {index}",
                "text": chunk_text,
            }
        )
    conn.execute(
        "UPDATE research_dossiers SET version=version+1 WHERE id='dossier_live'"
    )
    conn.execute(
        """
        INSERT INTO dossier_events
          (id, dossier_id, sequence_no, event_type, actor_type, actor_id,
           payload_json, created_at)
        VALUES ('event_operator_refresh', 'dossier_live', 2,
                'dossier.research_state_updated', 'test', NULL, '{}',
                '2026-07-15T00:00:00Z')
        """
    )
    conn.commit()
    DossierService(SQLiteDossierRepository(conn)).snapshot("dossier_live")
    result = run_expert_lens_depth_iteration(
        signal_context={
            "dossier_id": "dossier_live",
            "run_id": state_run_id,
            "dossier_snapshot_sha256": _latest_snapshot_sha256(conn),
            "title": "Kernel design autoresearch",
            "summary": "A measured autoresearch loop with implementation, evaluation, and falsification.",
            "topics": ["build", "world", "ablation", "eval"],
            "source_url": "https://example.test/primary",
            "as_of": "2026-07-15",
        },
        profiles=_profiles(),
        expert_corpus_documents=_strong_corpus(),
        source_document_chunks=source_chunks,
        idea_signatures=[
            {"lens_id": "minimal_builder_systems_lens"},
            {"lens_id": "world_model_causal_lens"},
            {"lens_id": "representation_ablation_lens"},
        ],
        loop_history=[],
        artifact_dir=tmp_path / "operator-runtime",
        run_id="golden_live_run_operator",
        ai_runner=fake_ai_runner,
        integrity_key=TASK11_KEY,
        iteration_id="golden_operator_iteration",
    )
    state = json.loads(Path(result["state_path"]).read_text(encoding="utf-8"))
    observed_non_loop_average = sum(
        float(item["score"])
        for item in result["evaluation"]["dimensions"]
        if item["dimension"] != "loop_closure"
    ) / len(
        [
            item
            for item in result["evaluation"]["dimensions"]
            if item["dimension"] != "loop_closure"
        ]
    )
    receipts = [
        {
            "receipt_id": "receipt_operator_fixture",
            "task_id": "depth_loop_loop_closure",
            "status": "validated",
            "evidence_ids": ["evidence_primary"],
        }
    ]
    history_item = {
        "iteration_id": "golden_operator_fixture_baseline",
        "observed_iteration_id": "golden_operator_iteration",
        "status": "completed",
        "completed_tasks": ["depth_loop_loop_closure"],
        "new_evidence_ids": ["evidence_primary"],
        "new_evidence_fingerprints": {"evidence_primary": "1" * 64},
        "receipts": receipts,
        "score_delta": 1.0,
        "baseline_non_loop_average_score": max(0.0, observed_non_loop_average - 1.0),
        "observed_non_loop_average_score": observed_non_loop_average,
        "quality_target_score": float(result["evaluation"]["target_score"]),
        "reanalyzed_evidence_ids": ["evidence_primary"],
        "reanalyzed_evidence_count": 1,
        "reanalyzed_with_new_evidence": True,
        "evidence_references": {
            "evidence_primary": ["neutral_output.key_claims[0].evidence_ids[0]"]
        },
    }
    improvement_receipt_sha256 = _canonical_sha256(
        {
            "completed_tasks": history_item["completed_tasks"],
            "new_evidence_ids": history_item["new_evidence_ids"],
            "new_evidence_fingerprints": history_item["new_evidence_fingerprints"],
            "receipts": receipts,
        }
    )
    attestation = {
        "schema_version": 2,
        "state_binding": state["state_binding"],
        "baseline_iteration_id": history_item["iteration_id"],
        "observed_iteration_id": history_item["observed_iteration_id"],
        "completed_tasks": history_item["completed_tasks"],
        "new_evidence_ids": history_item["new_evidence_ids"],
        "reanalyzed_evidence_ids": history_item["reanalyzed_evidence_ids"],
        "reanalyzed_evidence_count": 1,
        "evidence_references": history_item["evidence_references"],
        "score_delta": history_item["score_delta"],
        "baseline_non_loop_average_score": history_item[
            "baseline_non_loop_average_score"
        ],
        "observed_non_loop_average_score": observed_non_loop_average,
        "quality_target_score": history_item["quality_target_score"],
        "baseline_state_projection_sha256": "a" * 64,
        "observed_state_projection_sha256": _depth_state_projection_sha256(state),
        "baseline_non_loop_evaluation_sha256": "b" * 64,
        "observed_non_loop_evaluation_sha256": (
            _depth_non_loop_evaluation_sha256(result["evaluation"])
        ),
        "improvement_receipt_sha256": improvement_receipt_sha256,
        "receipts_sha256": _canonical_sha256(receipts),
    }
    history_item["closure_attestation"] = attestation
    history_item["closure_attestation_hmac_sha256"] = (
        _loop_closure_attestation_hmac(TASK11_KEY, attestation)
    )
    state["loop_history"] = [history_item]
    Path(result["state_path"]).write_text(
        json.dumps(state, ensure_ascii=False, sort_keys=True),
        encoding="utf-8",
    )
    evaluation = evaluate_expert_lens_depth(
        **{
            key: value
            for key, value in state.items()
            if key not in {"state_attestation", "state_attestation_hmac_sha256"}
        },
        loop_history_integrity_key=TASK11_KEY,
    )
    evaluation_path = write_depth_loop_evaluation(
        tmp_path / "operator-runtime",
        evaluation,
        iteration_id="golden_operator_iteration",
    )
    result.update(
        {
            "status": evaluation["status"],
            "evaluation": evaluation,
            "evaluation_path": str(evaluation_path),
        }
    )
    assert result["status"] == "pass"
    citations = {
        (citation["chunk_id"], citation["document_id"], citation["evidence_id"], citation["source_url"])
        for contribution in state["contributions"]
        for citation in contribution["corpus_citations"]
    }
    for index, (chunk_id, document_id, evidence_id, source_url) in enumerate(sorted(citations), 1):
        conn.execute(
            """
            INSERT INTO expert_corpus_documents
              (id, lens_id, source_person_id, source_id, source_url, document_type,
               trust_tier, title, abstract_or_summary, text_chunk_ref,
               citation_metadata_json, raw_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, 'paper', 'primary', ?, ?, ?, '{}', ?,
                    '2026-07-15T00:00:00Z', '2026-07-15T00:00:00Z')
            """,
            (
                f"expert_runtime_{index}",
                next(
                    contribution["operator_id"]
                    for contribution in state["contributions"]
                    if any(item["chunk_id"] == chunk_id for item in contribution["corpus_citations"])
                ),
                f"person_runtime_{index}",
                evidence_id,
                source_url,
                document_id,
                "Verified expert corpus text.",
                chunk_id,
                json.dumps({"evidence_id": evidence_id, "chunk_id": chunk_id}),
            ),
        )
    conn.execute(
        """
        INSERT INTO analysis_runs
          (id, run_id, contract_id, status, selected_topics_json,
           started_at, finished_at, raw_json)
        VALUES ('analysis_operator_runtime', 'golden_live_run', 'daily-heavy', 'completed',
                '["topic_autoresearch"]', '2026-07-15T00:00:00Z',
                '2026-07-15T00:03:00Z', '{}')
        """
    )
    conn.execute(
        """
        INSERT INTO analysis_artifacts
          (id, analysis_run_id, run_id, topic_id, status, artifact_json, quality_json,
           source_event_ids_json, artifact_path, created_at, updated_at)
        VALUES ('analysis_artifact_operator_runtime', 'analysis_operator_runtime',
                'golden_live_run', 'topic_autoresearch', 'accepted', ?, ?, '[]', ?,
                '2026-07-15T00:03:00Z', '2026-07-15T00:03:00Z')
        """,
        (
            json.dumps(
                {
                    "source_evidence_ids": ["evidence_primary", "evidence_secondary", "evidence_third"],
                    "expert_lens_depth": {
                        "status": "pass",
                        "state_path": result["state_path"],
                        "evaluation_path": result["evaluation_path"],
                    },
                }
            ),
            json.dumps({"status": "pass", "blockers": []}),
            result["state_path"],
        ),
    )
    conn.commit()


def _seed_persisted_paper_lineage(conn) -> None:
    paper_url = "https://arxiv.org/abs/2607.00001"
    paper_text = "Abstract method benchmark ablation results limitations. " * 24
    conn.execute(
        """
        INSERT INTO publications
          (id, entity_id, title, canonical_url, pdf_url, venue, published_at,
           doi, arxiv_id, raw_json)
        VALUES ('paper_autoresearch', NULL, 'Measured Autoresearch Loops', ?,
                'https://arxiv.org/pdf/2607.00001', 'arXiv', '2026-07-01',
                NULL, '2607.00001', ?)
        """,
        (paper_url, json.dumps({"authors": ["Researcher One"], "source_route": "arxiv_api"})),
    )
    conn.execute(
        """
        INSERT INTO source_documents
          (id, normalized_event_id, raw_event_id, source_url, title, source_type,
           privacy_scope, license_status, extraction_method, original_artifact_id,
           original_path, raw_json, created_at, updated_at)
        VALUES ('doc_paper_autoresearch', NULL, NULL, ?, 'Measured Autoresearch Loops',
                'paper', 'public', 'private_review_required', 'arxiv_html_fulltext',
                NULL, NULL, ?, '2026-07-15T00:00:00Z', '2026-07-15T00:00:00Z')
        """,
        (paper_url, json.dumps({"publication_id": "paper_autoresearch"})),
    )
    conn.execute(
        """
        INSERT INTO document_chunks
          (id, document_id, chunk_index, block_ids_json, text, char_count,
           content_hash, raw_json, created_at)
        VALUES ('chunk_paper_autoresearch', 'doc_paper_autoresearch', 0, '[]', ?, ?,
                'hash-paper-autoresearch', '{}', '2026-07-15T00:00:00Z')
        """,
        (paper_text, len(paper_text)),
    )
    conn.execute(
        """
        INSERT INTO dossier_evidence
          (id, dossier_id, evidence_id, evidence_type, ref_type, ref_id,
           source_document_id, document_chunk_id, relation_type, claim_type,
           confidence, privacy_scope, position, added_at, raw_json)
        VALUES ('de_evidence_paper', 'dossier_live', 'evidence_paper', 'document',
                'publication', 'paper_autoresearch', 'doc_paper_autoresearch',
                'chunk_paper_autoresearch', 'supports', 'fact', 0.92, 'public', 4,
                '2026-07-15T00:00:00Z', '{}')
        """
    )
    conn.execute("UPDATE research_dossiers SET version=version+1 WHERE id='dossier_live'")
    conn.execute(
        """
        INSERT INTO dossier_events
          (id, dossier_id, sequence_no, event_type, actor_type, actor_id,
           payload_json, created_at)
        VALUES ('event_paper_refresh', 'dossier_live', 2,
                'dossier.research_state_updated', 'test', NULL, '{}',
                '2026-07-15T00:00:00Z')
        """
    )
    conn.commit()
    DossierService(SQLiteDossierRepository(conn)).snapshot("dossier_live")
    conn.execute(
        """
        INSERT INTO analysis_runs
          (id, run_id, contract_id, status, selected_topics_json,
           started_at, finished_at, raw_json)
        VALUES ('analysis_paper_runtime', 'golden_live_run', 'daily-heavy', 'completed',
                '["topic_autoresearch"]', '2026-07-15T00:00:00Z',
                '2026-07-15T00:03:00Z', '{}')
        """
    )
    conn.execute(
        """
        INSERT INTO analysis_artifacts
          (id, analysis_run_id, run_id, topic_id, status, artifact_json, quality_json,
           source_event_ids_json, artifact_path, created_at, updated_at)
        VALUES ('analysis_artifact_paper_runtime', 'analysis_paper_runtime',
                'golden_live_run', 'topic_autoresearch', 'accepted', ?, ?, '[]', NULL,
                '2026-07-15T00:03:00Z', '2026-07-15T00:03:00Z')
        """,
        (
            json.dumps(
                {
                    "paper_lineage": {
                        "nodes": [
                            {
                                "publication_id": "paper_autoresearch",
                                "title": "Measured Autoresearch Loops",
                                "url": paper_url,
                                "node_type": "focal_paper",
                                "evidence_ids": ["evidence_paper"],
                            }
                        ],
                        "edges": [],
                    }
                }
            ),
            json.dumps({"status": "pass", "blockers": []}),
        ),
    )
    conn.commit()


def _seed_independent_formal_review_lanes(conn) -> None:
    conn.execute(
        """
        INSERT INTO analysis_runs
          (id, run_id, contract_id, status, selected_topics_json,
           started_at, finished_at, raw_json)
        VALUES ('analysis_formal_runtime', 'golden_live_run', 'daily-heavy', 'completed',
                '["topic_autoresearch"]', '2026-07-15T00:00:00Z',
                '2026-07-15T00:04:00Z', '{}')
        """
    )
    conn.execute(
        """
        INSERT INTO analysis_artifacts
          (id, analysis_run_id, run_id, topic_id, status, artifact_json, quality_json,
           source_event_ids_json, artifact_path, created_at, updated_at)
        VALUES ('analysis_artifact_formal_runtime', 'analysis_formal_runtime',
                'golden_live_run', 'topic_autoresearch', 'accepted', ?, ?, ?, NULL,
                '2026-07-15T00:04:00Z', '2026-07-15T00:04:00Z')
        """,
        (
            json.dumps(
                {
                    "source_evidence_ids": [
                        "evidence_primary",
                        "evidence_secondary",
                        "evidence_third",
                    ],
                    "qa_findings": {"blockers": []},
                }
            ),
            json.dumps({"status": "pass", "blockers": [], "overall_score": 0.91}),
            json.dumps(["evidence_primary", "evidence_secondary", "evidence_third"]),
        ),
    )
    for index, lane_id in enumerate(
        ("skeptical_qa_agent", "synthesis_forecast_agent"),
        start=1,
    ):
        conn.execute(
            """
            INSERT INTO analysis_rounds
              (id, analysis_run_id, topic_id, lane_id, round_index, status,
               artifact_id, summary, raw_json, created_at)
            VALUES (?, 'analysis_formal_runtime', 'topic_autoresearch', ?, 1,
                    'completed', ?, ?, ?, '2026-07-15T00:04:00Z')
            """,
            (
                f"formal_review_round_{index}",
                lane_id,
                f"formal_review_artifact_{index}",
                f"Grounded formal review stage {index} passed with explicit evidence.",
                json.dumps(
                    {
                        "summary": f"Grounded formal review stage {index}.",
                        "evidence_ids": [
                            "evidence_primary",
                            "evidence_secondary",
                            "evidence_third",
                        ],
                        "_ai": {
                            "status": "pass",
                            "provider": "cpa_chatgpt",
                            "model": "gpt-high",
                            "receipt_id": f"formal_model_receipt_{index}",
                        },
                        "_quality": {
                            "status": "pass",
                            "semantic_status": "pass",
                            "semantic_score": 0.88 + (index * 0.02),
                            "attempt_count": index,
                            "critic_findings": [],
                        },
                    }
                ),
            ),
        )
    conn.commit()


def _seed_persisted_formal_review_rounds(
    conn,
    tmp_path: Path,
    monkeypatch,
    *,
    fallback_rereview_round: int | None = None,
) -> None:
    integrity_key = b"getinfo-formal-review-test-key!!"
    monkeypatch.setenv("GETINFO_HARNESS_INTEGRITY_KEY", integrity_key.decode("utf-8"))
    artifact = {
        "source_evidence_ids": [
            "evidence_primary",
            "evidence_secondary",
            "evidence_third",
        ],
        "qa_findings": {"blockers": []},
        "answer": "initial grounded analysis",
    }
    conn.execute(
        """
        INSERT INTO analysis_runs
          (id, run_id, contract_id, status, selected_topics_json,
           started_at, finished_at, raw_json)
        VALUES ('analysis_formal_runtime', 'golden_live_run', 'daily-heavy', 'completed',
                '["topic_autoresearch"]', '2026-07-15T00:00:00Z',
                '2026-07-15T00:04:00Z', '{}')
        """
    )
    conn.execute(
        """
        INSERT INTO analysis_artifacts
          (id, analysis_run_id, run_id, topic_id, status, artifact_json, quality_json,
           source_event_ids_json, artifact_path, created_at, updated_at)
        VALUES ('analysis_artifact_formal_runtime', 'analysis_formal_runtime',
                'golden_live_run', 'topic_autoresearch', 'accepted', ?, ?, ?, NULL,
                '2026-07-15T00:04:00Z', '2026-07-15T00:04:00Z')
        """,
        (
            json.dumps(artifact),
            json.dumps({"status": "pass", "blockers": [], "overall_score": 0.91}),
            json.dumps(["evidence_primary", "evidence_secondary", "evidence_third"]),
        ),
    )
    snapshot = conn.execute(
        """
        SELECT id, content_sha256
        FROM dossier_snapshots
        WHERE dossier_id='dossier_live'
        ORDER BY dossier_version DESC, created_at DESC
        LIMIT 1
        """
    ).fetchone()
    evidence_ids = ("evidence_primary", "evidence_secondary", "evidence_third")
    context_sha256 = "d" * 64
    journal = GovernedInvocationJournal(
        tmp_path / "golden-run" / "governance" / "invocations.jsonl",
        integrity_key,
    )

    def digest(value: object) -> str:
        return hashlib.sha256(
            json.dumps(
                value,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()

    candidates = (
        artifact,
        {**artifact, "answer": "revised with mechanism and evidence"},
        {
            **artifact,
            "answer": "revised with mechanism, evidence, and falsification",
        },
    )
    for index in (1, 2):
        candidate = candidates[index - 1]
        revised_candidate = candidates[index]
        critic_id = f"formal_critic_receipt_{index}"
        rereview_id = f"formal_rereview_receipt_{index}"
        formal_revision = {
            "round_id": f"formal_round_{index}",
            "candidate": candidate,
            "candidate_sha256": digest(candidate),
            "critic_invocation_receipt_id": critic_id,
            "revision_requirements": [
                "add mechanism detail",
                "add falsification boundary",
            ],
            "revised_candidate": revised_candidate,
            "revised_candidate_sha256": digest(revised_candidate),
            "re_review_invocation_receipt_id": rereview_id,
            "context_receipt_sha256": context_sha256,
            "evidence_ids": list(evidence_ids),
        }
        conn.execute(
            """
            INSERT INTO analysis_rounds
              (id, analysis_run_id, topic_id, lane_id, round_index, status,
               artifact_id, summary, raw_json, created_at)
            VALUES (?, 'analysis_formal_runtime', 'topic_autoresearch',
                    'formal_revision_agent', ?, 'completed', ?,
                    'Linked formal revision with governed critic and re-review.',
                    ?, '2026-07-15T00:04:00Z')
            """,
            (
                f"formal_review_round_{index}",
                index,
                f"formal_review_artifact_{index}",
                json.dumps({"formal_revision": formal_revision}),
            ),
        )
        for stage, receipt_id, receipt_candidate, fallback in (
            ("formal_critic", critic_id, candidate, False),
            (
                "formal_re_review",
                rereview_id,
                revised_candidate,
                fallback_rereview_round == index,
            ),
        ):
            journal.append(
                GovernedInvocationReceipt(
                    receipt_id=receipt_id,
                    stage=stage,
                    dossier_id="dossier_live",
                    snapshot_id=str(snapshot["id"]),
                    snapshot_sha256=str(snapshot["content_sha256"]),
                    context_id="formal_context",
                    context_receipt_sha256=context_sha256,
                    evidence_ids=evidence_ids,
                    provider="cpa_chatgpt",
                    model="gpt-xhigh",
                    model_call_id=f"call_{receipt_id}",
                    permit_id=f"permit_{receipt_id}",
                    status="completed",
                    fallback_used=fallback,
                    critic_status="pass",
                    candidate_sha256=digest(receipt_candidate),
                    created_at="2026-07-15T00:04:00Z",
                )
            )
    conn.commit()


def test_finalizer_materializes_only_runtime_provable_components(tmp_path: Path) -> None:
    conn = _prepared_database(tmp_path)

    result = finalize_golden_dossier_run(
        conn,
        run_id="golden_live_run",
        case_id="kernel_design_autoresearch",
        dossier_id="dossier_live",
        artifact_dir=tmp_path / "golden-run",
        config_path=ROOT / "config" / "golden-dossiers.yaml",
    )

    rows = conn.execute(
        "SELECT artifact_type, uri FROM artifacts WHERE run_id='golden_live_run'"
    ).fetchall()
    artifact_types = [str(row[0]) for row in rows]
    assert artifact_types.count("golden_research_action") == 1
    assert artifact_types.count("golden_experiment_result") == 1
    assert artifact_types.count("golden_output_view") == 4
    assert artifact_types.count("golden_privacy_review") == 1

    # A finalizer may package and verify runtime facts, but it cannot invent
    # missing model, debate, atlas, or human/visual review stages.
    assert "golden_model_receipt" not in artifact_types
    assert "golden_operator_analysis" not in artifact_types
    assert "golden_paper_atlas" not in artifact_types
    assert "golden_formal_review" not in artifact_types
    assert "golden_visual_review" not in artifact_types

    assert result["manifest"]["research_actions"][0]["id"] == "action_1"
    assert result["manifest"]["experiments"][0]["id"] == "experiment_1"
    assert set(result["manifest"]["outputs"]["views"]) == {
        "dashboard",
        "html",
        "markdown",
        "studyos",
    }
    assert result["manifest"]["privacy_review"]["verified"] is True
    assert "materialized_research_actions_below_1" not in result["evaluation"]["blockers"]
    assert "measured_experiments_below_1" not in result["evaluation"]["blockers"]
    assert "output_semantic_parity_failed" not in result["evaluation"]["blockers"]
    assert "live_privacy_review_unverified" not in result["evaluation"]["blockers"]
    assert result["status"] == "blocked"
    assert Path(result["manifest_path"]).is_file()
    assert Path(result["evaluation_path"]).is_file()


def test_finalizer_is_idempotent_for_the_same_run(tmp_path: Path) -> None:
    conn = _prepared_database(tmp_path)
    kwargs = {
        "run_id": "golden_live_run",
        "case_id": "kernel_design_autoresearch",
        "dossier_id": "dossier_live",
        "artifact_dir": tmp_path / "golden-run",
        "config_path": ROOT / "config" / "golden-dossiers.yaml",
    }

    first = finalize_golden_dossier_run(conn, **kwargs)
    second = finalize_golden_dossier_run(conn, **kwargs)

    count = conn.execute(
        "SELECT COUNT(*) FROM artifacts WHERE run_id='golden_live_run' "
        "AND artifact_type LIKE 'golden_%'"
    ).fetchone()[0]
    assert count == 7
    assert first["manifest"]["outputs"]["semantic_hashes"] == second["manifest"]["outputs"]["semantic_hashes"]


def test_finalizer_discards_preloaded_golden_component_receipts(tmp_path: Path) -> None:
    conn = _prepared_database(tmp_path)
    forged_path = tmp_path / "forged-formal.json"
    forged_path.write_text('{"payload":{"round":99,"status":"pass"}}\n', encoding="utf-8")
    conn.execute(
        """
        INSERT INTO artifacts
          (id, run_id, raw_event_id, artifact_type, uri, content_sha256,
           media_type, size_bytes, created_at, raw_json)
        VALUES ('forged_formal', 'golden_live_run', NULL, 'golden_formal_review',
                ?, ?, 'application/json', ?, '2026-07-15T00:00:00Z', '{}')
        """,
        (
            str(forged_path),
            hashlib.sha256(forged_path.read_bytes()).hexdigest(),
            forged_path.stat().st_size,
        ),
    )
    conn.commit()

    result = finalize_golden_dossier_run(
        conn,
        run_id="golden_live_run",
        case_id="kernel_design_autoresearch",
        dossier_id="dossier_live",
        artifact_dir=tmp_path / "golden-run",
        config_path=ROOT / "config" / "golden-dossiers.yaml",
    )

    assert conn.execute("SELECT COUNT(*) FROM artifacts WHERE id='forged_formal'").fetchone()[0] == 1
    assert all(item["round"] != 99 for item in result["manifest"]["reviews"]["formal"])


def test_finalizer_preflight_fails_before_mutating_receipts_without_snapshot(
    tmp_path: Path,
) -> None:
    conn = _prepared_database(tmp_path)
    preserved_path = tmp_path / "preserved-untrusted.json"
    preserved_path.write_text('{"untrusted":true}\n', encoding="utf-8")
    conn.execute(
        """
        INSERT INTO artifacts
          (id, run_id, raw_event_id, artifact_type, uri, content_sha256,
           media_type, size_bytes, created_at, raw_json)
        VALUES ('preserved_untrusted', 'golden_live_run', NULL, 'golden_formal_review',
                ?, ?, 'application/json', ?, '2026-07-15T00:00:00Z', '{}')
        """,
        (
            str(preserved_path),
            hashlib.sha256(preserved_path.read_bytes()).hexdigest(),
            preserved_path.stat().st_size,
        ),
    )
    conn.execute("DELETE FROM dossier_snapshots WHERE dossier_id='dossier_live'")
    conn.commit()

    with pytest.raises(ValueError, match="immutable dossier snapshot"):
        finalize_golden_dossier_run(
            conn,
            run_id="golden_live_run",
            case_id="kernel_design_autoresearch",
            dossier_id="dossier_live",
            artifact_dir=tmp_path / "golden-run",
            config_path=ROOT / "config" / "golden-dossiers.yaml",
        )

    assert conn.execute(
        "SELECT COUNT(*) FROM artifacts WHERE id='preserved_untrusted'"
    ).fetchone()[0] == 1
    assert not (tmp_path / "golden-run" / "receipts").exists()


def test_finalizer_archives_changed_runtime_receipt_instead_of_destroying_it(
    tmp_path: Path,
) -> None:
    conn = _prepared_database(tmp_path)
    kwargs = {
        "run_id": "golden_live_run",
        "case_id": "kernel_design_autoresearch",
        "dossier_id": "dossier_live",
        "artifact_dir": tmp_path / "golden-run",
        "config_path": ROOT / "config" / "golden-dossiers.yaml",
    }
    finalize_golden_dossier_run(conn, **kwargs)
    prior = conn.execute(
        """
        SELECT id, uri, content_sha256
        FROM artifacts
        WHERE run_id='golden_live_run' AND artifact_type='golden_research_action'
        ORDER BY id
        LIMIT 1
        """
    ).fetchone()
    assert prior is not None
    prior_bytes = Path(prior["uri"]).read_bytes()

    action = json.loads(
        conn.execute(
            "SELECT action_json FROM research_action_items WHERE id='action_1'"
        ).fetchone()[0]
    )
    action_path = Path(action["outcome"]["artifact_paths"][0])
    action_path.write_text('{"status":"materialized","revision":2}\n', encoding="utf-8")
    finalize_golden_dossier_run(conn, **kwargs)

    history = conn.execute(
        """
        SELECT uri, content_sha256
        FROM artifacts
        WHERE run_id='golden_live_run' AND artifact_type='golden_receipt_history'
        ORDER BY id
        """
    ).fetchall()
    assert history
    assert any(
        Path(row["uri"]).read_bytes() == prior_bytes
        and row["content_sha256"] == prior["content_sha256"]
        for row in history
    )


def test_finalizer_does_not_certify_an_action_with_a_missing_artifact(tmp_path: Path) -> None:
    conn = _prepared_database(tmp_path)
    _point_action_at(conn, tmp_path / "missing-action-output.json")

    result = finalize_golden_dossier_run(
        conn,
        run_id="golden_live_run",
        case_id="kernel_design_autoresearch",
        dossier_id="dossier_live",
        artifact_dir=tmp_path / "golden-run",
        config_path=ROOT / "config" / "golden-dossiers.yaml",
    )

    count = conn.execute(
        "SELECT COUNT(*) FROM artifacts WHERE run_id='golden_live_run' "
        "AND artifact_type='golden_research_action'"
    ).fetchone()[0]
    assert count == 0
    assert result["manifest"]["research_actions"] == []
    assert "materialized_research_actions_below_1" in result["evaluation"]["blockers"]
    assert result["producer_diagnostics"]["research_actions"] == {
        "eligible": 1,
        "receipts_written": 0,
        "blocked": ["action_artifact_missing:action_1"],
    }


def test_finalizer_does_not_borrow_actions_or_experiments_from_another_topic(
    tmp_path: Path,
) -> None:
    conn = _prepared_database(tmp_path)
    conn.execute(
        "UPDATE research_action_items SET topic_id='topic_other' WHERE id='action_1'"
    )
    conn.execute(
        "UPDATE experiment_runs SET topic_id='topic_other' WHERE id='experiment_1'"
    )
    conn.execute(
        "UPDATE experiment_decisions SET topic_id='topic_other' WHERE experiment_run_id='experiment_1'"
    )
    conn.commit()

    result = finalize_golden_dossier_run(
        conn,
        run_id="golden_live_run",
        case_id="kernel_design_autoresearch",
        dossier_id="dossier_live",
        artifact_dir=tmp_path / "golden-run",
        config_path=ROOT / "config" / "golden-dossiers.yaml",
    )

    assert result["manifest"]["research_actions"] == []
    assert result["manifest"]["experiments"] == []
    assert result["producer_diagnostics"]["research_actions"]["eligible"] == 0
    assert result["producer_diagnostics"]["experiments"]["eligible"] == 0


def test_finalizer_rejects_measured_experiment_without_snapshot_evidence(
    tmp_path: Path,
) -> None:
    conn = _prepared_database(tmp_path)
    conn.execute(
        "UPDATE experiment_runs SET plan_json='{}', raw_json='{}' WHERE id='experiment_1'"
    )
    conn.commit()

    result = finalize_golden_dossier_run(
        conn,
        run_id="golden_live_run",
        case_id="kernel_design_autoresearch",
        dossier_id="dossier_live",
        artifact_dir=tmp_path / "golden-run",
        config_path=ROOT / "config" / "golden-dossiers.yaml",
    )

    assert result["manifest"]["experiments"] == []
    assert result["producer_diagnostics"]["experiments"]["blocked"] == [
        "experiment_evidence_unresolved:experiment_1"
    ]


def test_finalizer_rejects_blueprint_validation_as_research_measurement(
    tmp_path: Path,
) -> None:
    conn = _prepared_database(tmp_path)
    row = conn.execute(
        "SELECT metric_json, raw_json FROM result_evaluations WHERE experiment_run_id='experiment_1'"
    ).fetchone()
    metrics = json.loads(row["metric_json"])
    evaluation_raw = json.loads(row["raw_json"])
    metrics["measurement_class"] = "blueprint_validation"
    metrics["metric_name"] = "blueprint_executability"
    evaluation_raw["measurement_class"] = "blueprint_validation"
    conn.execute(
        "UPDATE result_evaluations SET metric_json=?, raw_json=? WHERE experiment_run_id='experiment_1'",
        (json.dumps(metrics), json.dumps(evaluation_raw)),
    )
    conn.commit()

    result = finalize_golden_dossier_run(
        conn,
        run_id="golden_live_run",
        case_id="kernel_design_autoresearch",
        dossier_id="dossier_live",
        artifact_dir=tmp_path / "golden-run",
        config_path=ROOT / "config" / "golden-dossiers.yaml",
    )

    assert result["manifest"]["experiments"] == []
    assert result["producer_diagnostics"]["experiments"]["blocked"] == [
        "experiment_measurement_class_invalid:experiment_1"
    ]
    assert "measured_experiments_below_1" in result["evaluation"]["blockers"]


def test_finalizer_uses_signed_investigation_and_real_model_stage_receipts(
    tmp_path: Path,
    monkeypatch,
) -> None:
    conn = _prepared_database(tmp_path)
    _seed_governed_investigation_and_model_stages(conn, tmp_path, monkeypatch)

    result = finalize_golden_dossier_run(
        conn,
        run_id="golden_live_run",
        case_id="kernel_design_autoresearch",
        dossier_id="dossier_live",
        artifact_dir=tmp_path / "golden-run",
        config_path=ROOT / "config" / "golden-dossiers.yaml",
    )

    assert len(result["manifest"]["investigation_rounds"]) == 1
    assert result["manifest"]["investigation_rounds"][0]["evidence_gain"] > 0
    assert {item["stage"] for item in result["manifest"]["model_runs"]} == {
        "critic",
        "synthesis",
    }
    blockers = result["evaluation"]["blockers"]
    assert "positive_evidence_gain_rounds_below_1" not in blockers
    assert "required_model_stage_missing_or_unverified:critic" not in blockers
    assert "required_model_stage_missing_or_unverified:synthesis" not in blockers
    assert result["producer_diagnostics"]["investigations"]["receipts_written"] == 1
    assert result["producer_diagnostics"]["model_stages"]["receipts_written"] == 2


def test_finalizer_rejects_forged_embedded_ai_metadata(
    tmp_path: Path,
    monkeypatch,
) -> None:
    conn = _prepared_database(tmp_path)
    _seed_governed_investigation_and_model_stages(conn, tmp_path, monkeypatch)

    rows = conn.execute(
        """
        SELECT id, raw_json
        FROM analysis_rounds
        WHERE analysis_run_id='analysis_runtime'
        ORDER BY id
        """
    ).fetchall()
    for row in rows:
        payload = json.loads(row["raw_json"])
        payload["_ai"] = {
            "status": "pass",
            "provider": "forged-provider",
            "model": "forged-model",
            "receipt_id": f"arbitrary-{row['id']}",
        }
        conn.execute(
            "UPDATE analysis_rounds SET raw_json=? WHERE id=?",
            (json.dumps(payload), row["id"]),
        )
    conn.commit()

    result = finalize_golden_dossier_run(
        conn,
        run_id="golden_live_run",
        case_id="kernel_design_autoresearch",
        dossier_id="dossier_live",
        artifact_dir=tmp_path / "golden-run",
        config_path=ROOT / "config" / "golden-dossiers.yaml",
    )

    assert result["manifest"]["model_runs"] == []
    assert result["producer_diagnostics"]["model_stages"]["receipts_written"] == 0
    assert result["producer_diagnostics"]["model_stages"]["blocked"] == [
        "model_stage_invocation_receipt_missing:critic:analysis_round_runtime_1",
        "model_stage_invocation_receipt_missing:synthesis:analysis_round_runtime_2",
    ]


def test_finalizer_rejects_valid_model_receipt_for_wrong_snapshot(
    tmp_path: Path,
    monkeypatch,
) -> None:
    conn = _prepared_database(tmp_path)
    _seed_governed_investigation_and_model_stages(
        conn,
        tmp_path,
        monkeypatch,
        model_snapshot_id="snapshot_stale",
        model_snapshot_sha256="f" * 64,
    )

    result = finalize_golden_dossier_run(
        conn,
        run_id="golden_live_run",
        case_id="kernel_design_autoresearch",
        dossier_id="dossier_live",
        artifact_dir=tmp_path / "golden-run",
        config_path=ROOT / "config" / "golden-dossiers.yaml",
    )

    assert result["manifest"]["model_runs"] == []
    assert result["producer_diagnostics"]["model_stages"]["receipts_written"] == 0
    assert result["producer_diagnostics"]["model_stages"]["blocked"] == [
        "model_stage_deferred_stale_snapshot:critic:analysis_round_runtime_1",
        "model_stage_deferred_stale_snapshot:synthesis:analysis_round_runtime_2",
    ]


def test_finalizer_materializes_only_governed_expert_operator_analysis(
    tmp_path: Path,
    monkeypatch,
) -> None:
    conn = _prepared_database(tmp_path)
    monkeypatch.setenv("GETINFO_HARNESS_INTEGRITY_KEY", TASK11_KEY.decode("utf-8"))
    _seed_governed_operator_analysis(conn, tmp_path)

    result = finalize_golden_dossier_run(
        conn,
        run_id="golden_live_run",
        case_id="kernel_design_autoresearch",
        dossier_id="dossier_live",
        artifact_dir=tmp_path / "golden-run",
        config_path=ROOT / "config" / "golden-dossiers.yaml",
    )

    assert "operator_analysis" in result["manifest"], result["producer_diagnostics"][
        "operator_analysis"
    ]
    operator = result["manifest"]["operator_analysis"]
    assert operator["neutral_baseline"] == {
        "status": "pass",
        "evidence_ids": ["evidence_primary", "evidence_secondary", "evidence_third"],
    }
    assert len(operator["contributions"]) == 3
    assert all(item["expert_corpus_chunk_ids"] for item in operator["contributions"])
    assert all(item["evidence_ids"] for item in operator["contributions"])
    assert operator["debate"]["status"] == "pass"
    assert "neutral_baseline_missing_or_unverified" not in result["evaluation"]["blockers"]
    assert "grounded_operator_contributions_below_3" not in result["evaluation"]["blockers"]
    assert result["producer_diagnostics"]["operator_analysis"]["receipts_written"] == 1


def test_finalizer_rejects_signed_operator_state_replayed_from_an_old_run(
    tmp_path: Path,
    monkeypatch,
) -> None:
    conn = _prepared_database(tmp_path)
    monkeypatch.setenv("GETINFO_HARNESS_INTEGRITY_KEY", TASK11_KEY.decode("utf-8"))
    _seed_governed_operator_analysis(
        conn,
        tmp_path,
        state_run_id="previous_golden_run",
    )

    result = finalize_golden_dossier_run(
        conn,
        run_id="golden_live_run",
        case_id="kernel_design_autoresearch",
        dossier_id="dossier_live",
        artifact_dir=tmp_path / "golden-run",
        config_path=ROOT / "config" / "golden-dossiers.yaml",
    )

    assert not result["manifest"].get("operator_analysis")
    assert result["producer_diagnostics"]["operator_analysis"] == {
        "eligible": 1,
        "receipts_written": 0,
        "blocked": [
            "operator_state_run_mismatch:analysis_artifact_operator_runtime"
        ],
    }


def test_finalizer_builds_paper_atlas_only_from_resolved_lineage_nodes(
    tmp_path: Path,
) -> None:
    conn = _prepared_database(tmp_path)
    _seed_persisted_paper_lineage(conn)

    result = finalize_golden_dossier_run(
        conn,
        run_id="golden_live_run",
        case_id="kernel_design_autoresearch",
        dossier_id="dossier_live",
        artifact_dir=tmp_path / "golden-run",
        config_path=ROOT / "config" / "golden-dossiers.yaml",
    )

    assert result["manifest"]["paper_atlas"] == {
        "factual_node_count": 1,
        "evidence_resolved_node_count": 1,
        "factual_edge_count": 0,
        "evidence_resolved_edge_count": 0,
    }
    assert "paper_atlas_evidence_coverage_below_0.95" not in result["evaluation"]["blockers"]
    assert result["producer_diagnostics"]["paper_atlas"] == {
        "eligible": 1,
        "factual_nodes": 1,
        "resolved_nodes": 1,
        "factual_edges": 0,
        "resolved_edges": 0,
        "receipts_written": 1,
        "blocked": [],
    }


def test_finalizer_requires_and_materializes_a_resolved_paper_lineage_edge(
    tmp_path: Path,
) -> None:
    conn = _prepared_database(tmp_path)
    _seed_persisted_paper_lineage(conn)
    related_url = "https://arxiv.org/abs/2606.00002"
    related_text = "Prior method and benchmark evidence for measured search loops. " * 24
    conn.execute(
        """
        INSERT INTO publications
          (id, entity_id, title, canonical_url, pdf_url, venue, published_at,
           doi, arxiv_id, raw_json)
        VALUES ('paper_prior', NULL, 'Prior Measured Search Loops', ?,
                'https://arxiv.org/pdf/2606.00002', 'arXiv', '2026-06-01',
                NULL, '2606.00002', '{}')
        """,
        (related_url,),
    )
    conn.execute(
        """
        INSERT INTO source_documents
          (id, normalized_event_id, raw_event_id, source_url, title, source_type,
           privacy_scope, license_status, extraction_method, original_artifact_id,
           original_path, raw_json, created_at, updated_at)
        VALUES ('doc_paper_prior', NULL, NULL, ?, 'Prior Measured Search Loops',
                'paper', 'public', 'private_review_required', 'arxiv_html_fulltext',
                NULL, NULL, '{"publication_id":"paper_prior"}',
                '2026-07-15T00:00:00Z', '2026-07-15T00:00:00Z')
        """,
        (related_url,),
    )
    conn.execute(
        """
        INSERT INTO document_chunks
          (id, document_id, chunk_index, block_ids_json, text, char_count,
           content_hash, raw_json, created_at)
        VALUES ('chunk_paper_prior', 'doc_paper_prior', 0, '[]', ?, ?,
                'hash-paper-prior', '{}', '2026-07-15T00:00:00Z')
        """,
        (related_text, len(related_text)),
    )
    conn.execute(
        """
        INSERT INTO dossier_evidence
          (id, dossier_id, evidence_id, evidence_type, ref_type, ref_id,
           source_document_id, document_chunk_id, relation_type, claim_type,
           confidence, privacy_scope, position, added_at, raw_json)
        VALUES ('de_evidence_prior', 'dossier_live', 'evidence_prior', 'document',
                'publication', 'paper_prior', 'doc_paper_prior', 'chunk_paper_prior',
                'supports', 'fact', 0.91, 'public', 5,
                '2026-07-15T00:00:00Z', '{}')
        """
    )
    row = conn.execute(
        "SELECT artifact_json FROM analysis_artifacts "
        "WHERE id='analysis_artifact_paper_runtime'"
    ).fetchone()
    artifact = json.loads(row[0])
    artifact["paper_lineage"]["nodes"].append(
        {
            "publication_id": "paper_prior",
            "title": "Prior Measured Search Loops",
            "url": related_url,
            "node_type": "prior_work",
            "evidence_ids": ["evidence_prior"],
        }
    )
    artifact["paper_lineage"]["edges"].append(
        {
            "source_publication_id": "paper_prior",
            "target_publication_id": "paper_autoresearch",
            "relation_type": "method_predecessor",
            "evidence_ids": ["evidence_prior", "evidence_paper"],
        }
    )
    conn.execute(
        "UPDATE analysis_artifacts SET artifact_json=? "
        "WHERE id='analysis_artifact_paper_runtime'",
        (json.dumps(artifact),),
    )
    conn.execute(
        "UPDATE research_dossiers SET version=version+1 WHERE id='dossier_live'"
    )
    conn.execute(
        """
        INSERT INTO dossier_events
          (id, dossier_id, sequence_no, event_type, actor_type, actor_id,
           payload_json, created_at)
        VALUES ('event_paper_graph_refresh', 'dossier_live', 3,
                'dossier.research_state_updated', 'test', NULL, '{}',
                '2026-07-15T00:01:00Z')
        """
    )
    conn.commit()
    DossierService(SQLiteDossierRepository(conn)).snapshot("dossier_live")

    result = finalize_golden_dossier_run(
        conn,
        run_id="golden_live_run",
        case_id="kernel_design_autoresearch",
        dossier_id="dossier_live",
        artifact_dir=tmp_path / "golden-run",
        config_path=ROOT / "config" / "golden-dossiers.yaml",
    )

    assert result["manifest"]["paper_atlas"] == {
        "factual_node_count": 2,
        "evidence_resolved_node_count": 2,
        "factual_edge_count": 1,
        "evidence_resolved_edge_count": 1,
    }
    assert "paper_atlas_resolved_nodes_below_2" not in result["evaluation"]["blockers"]
    assert "paper_atlas_resolved_edges_below_1" not in result["evaluation"]["blockers"]
    assert result["producer_diagnostics"]["paper_atlas"] == {
        "eligible": 1,
        "factual_nodes": 2,
        "resolved_nodes": 2,
        "factual_edges": 1,
        "resolved_edges": 1,
        "receipts_written": 1,
        "blocked": [],
    }


def test_finalizer_does_not_resolve_paper_edge_with_unrelated_dossier_evidence(
    tmp_path: Path,
) -> None:
    conn = _prepared_database(tmp_path)
    _seed_persisted_paper_lineage(conn)
    related_url = "https://arxiv.org/abs/2606.00002"
    related_text = "Prior method and benchmark evidence for measured search loops. " * 24
    conn.execute(
        """
        INSERT INTO publications
          (id, entity_id, title, canonical_url, pdf_url, venue, published_at,
           doi, arxiv_id, raw_json)
        VALUES ('paper_prior', NULL, 'Prior Measured Search Loops', ?,
                'https://arxiv.org/pdf/2606.00002', 'arXiv', '2026-06-01',
                NULL, '2606.00002', '{}')
        """,
        (related_url,),
    )
    conn.execute(
        """
        INSERT INTO source_documents
          (id, normalized_event_id, raw_event_id, source_url, title, source_type,
           privacy_scope, license_status, extraction_method, original_artifact_id,
           original_path, raw_json, created_at, updated_at)
        VALUES ('doc_paper_prior', NULL, NULL, ?, 'Prior Measured Search Loops',
                'paper', 'public', 'private_review_required', 'arxiv_html_fulltext',
                NULL, NULL, '{"publication_id":"paper_prior"}',
                '2026-07-15T00:00:00Z', '2026-07-15T00:00:00Z')
        """,
        (related_url,),
    )
    conn.execute(
        """
        INSERT INTO document_chunks
          (id, document_id, chunk_index, block_ids_json, text, char_count,
           content_hash, raw_json, created_at)
        VALUES ('chunk_paper_prior', 'doc_paper_prior', 0, '[]', ?, ?,
                'hash-paper-prior', '{}', '2026-07-15T00:00:00Z')
        """,
        (related_text, len(related_text)),
    )
    conn.execute(
        """
        INSERT INTO dossier_evidence
          (id, dossier_id, evidence_id, evidence_type, ref_type, ref_id,
           source_document_id, document_chunk_id, relation_type, claim_type,
           confidence, privacy_scope, position, added_at, raw_json)
        VALUES ('de_evidence_prior', 'dossier_live', 'evidence_prior', 'document',
                'publication', 'paper_prior', 'doc_paper_prior', 'chunk_paper_prior',
                'supports', 'fact', 0.91, 'public', 5,
                '2026-07-15T00:00:00Z', '{}')
        """
    )
    row = conn.execute(
        "SELECT artifact_json FROM analysis_artifacts "
        "WHERE id='analysis_artifact_paper_runtime'"
    ).fetchone()
    artifact = json.loads(row[0])
    artifact["paper_lineage"]["nodes"].append(
        {
            "publication_id": "paper_prior",
            "title": "Prior Measured Search Loops",
            "url": related_url,
            "node_type": "prior_work",
            "evidence_ids": ["evidence_prior"],
        }
    )
    artifact["paper_lineage"]["edges"].append(
        {
            "source_publication_id": "paper_prior",
            "target_publication_id": "paper_autoresearch",
            "relation_type": "method_predecessor",
            "evidence_ids": ["evidence_primary"],
        }
    )
    conn.execute(
        "UPDATE analysis_artifacts SET artifact_json=? "
        "WHERE id='analysis_artifact_paper_runtime'",
        (json.dumps(artifact),),
    )
    conn.execute(
        "UPDATE research_dossiers SET version=version+1 WHERE id='dossier_live'"
    )
    conn.execute(
        """
        INSERT INTO dossier_events
          (id, dossier_id, sequence_no, event_type, actor_type, actor_id,
           payload_json, created_at)
        VALUES ('event_unrelated_paper_edge', 'dossier_live', 3,
                'dossier.research_state_updated', 'test', NULL, '{}',
                '2026-07-15T00:01:00Z')
        """
    )
    conn.commit()
    DossierService(SQLiteDossierRepository(conn)).snapshot("dossier_live")

    result = finalize_golden_dossier_run(
        conn,
        run_id="golden_live_run",
        case_id="kernel_design_autoresearch",
        dossier_id="dossier_live",
        artifact_dir=tmp_path / "golden-run",
        config_path=ROOT / "config" / "golden-dossiers.yaml",
    )

    paper_atlas = result["producer_diagnostics"]["paper_atlas"]
    assert paper_atlas["factual_edges"] == 1
    assert paper_atlas["resolved_edges"] == 0
    assert paper_atlas["blocked"] == [
        "paper_edge_document_evidence_unverified:"
        "paper_prior:paper_autoresearch:method_predecessor"
    ]


def test_finalizer_does_not_resolve_paper_atlas_node_with_mismatched_evidence(
    tmp_path: Path,
) -> None:
    conn = _prepared_database(tmp_path)
    _seed_persisted_paper_lineage(conn)
    row = conn.execute(
        "SELECT artifact_json FROM analysis_artifacts "
        "WHERE id='analysis_artifact_paper_runtime'"
    ).fetchone()
    artifact = json.loads(row[0])
    artifact["paper_lineage"]["nodes"][0]["evidence_ids"] = ["evidence_primary"]
    conn.execute(
        "UPDATE analysis_artifacts SET artifact_json=? "
        "WHERE id='analysis_artifact_paper_runtime'",
        (json.dumps(artifact),),
    )
    conn.commit()

    result = finalize_golden_dossier_run(
        conn,
        run_id="golden_live_run",
        case_id="kernel_design_autoresearch",
        dossier_id="dossier_live",
        artifact_dir=tmp_path / "golden-run",
        config_path=ROOT / "config" / "golden-dossiers.yaml",
    )

    assert result["manifest"]["paper_atlas"] == {
        "factual_node_count": 1,
        "evidence_resolved_node_count": 0,
        "factual_edge_count": 0,
        "evidence_resolved_edge_count": 0,
    }
    assert "paper_atlas_evidence_coverage_below_threshold" in result["evaluation"]["blockers"]
    assert result["producer_diagnostics"]["paper_atlas"]["blocked"] == [
        "paper_document_evidence_unverified:paper_autoresearch"
    ]


def test_two_independent_lanes_do_not_count_as_two_revision_rounds(
    tmp_path: Path,
    monkeypatch,
) -> None:
    conn = _prepared_database(tmp_path)
    _seed_independent_formal_review_lanes(conn)
    monkeypatch.setattr(
        "getinfo.dossiers.golden_runtime.capture_chrome_screenshot",
        lambda url, out_path, **kwargs: ScreenshotResult(
            url, str(out_path), 0, 0, False, None, "capture intentionally disabled"
        ),
    )

    result = finalize_golden_dossier_run(
        conn,
        run_id="golden_live_run",
        case_id="kernel_design_autoresearch",
        dossier_id="dossier_live",
        artifact_dir=tmp_path / "golden-run",
        config_path=ROOT / "config" / "golden-dossiers.yaml",
    )

    assert result["manifest"]["reviews"]["formal"] == []
    assert "formal_review_rounds_below_2" in result["evaluation"]["blockers"]
    assert result["producer_diagnostics"]["formal_reviews"] == {
        "eligible": 2,
        "receipts_written": 0,
        "blocked": ["formal_review_revision_chain_missing"],
    }


def test_finalizer_materializes_two_linked_governed_revision_rounds(
    tmp_path: Path,
    monkeypatch,
) -> None:
    conn = _prepared_database(tmp_path)
    _seed_persisted_formal_review_rounds(conn, tmp_path, monkeypatch)
    monkeypatch.setattr(
        "getinfo.dossiers.golden_runtime.capture_chrome_screenshot",
        lambda url, out_path, **kwargs: ScreenshotResult(
            url, str(out_path), 0, 0, False, None, "capture intentionally disabled"
        ),
    )

    result = finalize_golden_dossier_run(
        conn,
        run_id="golden_live_run",
        case_id="kernel_design_autoresearch",
        dossier_id="dossier_live",
        artifact_dir=tmp_path / "golden-run",
        config_path=ROOT / "config" / "golden-dossiers.yaml",
    )

    assert result["manifest"]["reviews"]["formal"] == [
        {"round": 1, "status": "pass", "critical_blockers": []},
        {"round": 2, "status": "pass", "critical_blockers": []},
    ]
    assert result["producer_diagnostics"]["formal_reviews"] == {
        "eligible": 2,
        "receipts_written": 2,
        "blocked": [],
    }


def test_finalizer_rejects_formal_review_round_with_model_fallback(
    tmp_path: Path,
    monkeypatch,
) -> None:
    conn = _prepared_database(tmp_path)
    _seed_persisted_formal_review_rounds(
        conn,
        tmp_path,
        monkeypatch,
        fallback_rereview_round=2,
    )
    monkeypatch.setattr(
        "getinfo.dossiers.golden_runtime.capture_chrome_screenshot",
        lambda url, out_path, **kwargs: ScreenshotResult(
            url, str(out_path), 0, 0, False, None, "capture intentionally disabled"
        ),
    )
    result = finalize_golden_dossier_run(
        conn,
        run_id="golden_live_run",
        case_id="kernel_design_autoresearch",
        dossier_id="dossier_live",
        artifact_dir=tmp_path / "golden-run",
        config_path=ROOT / "config" / "golden-dossiers.yaml",
    )

    assert len(result["manifest"]["reviews"]["formal"]) == 1
    assert "formal_review_rounds_below_2" in result["evaluation"]["blockers"]
    assert result["producer_diagnostics"]["formal_reviews"]["blocked"] == [
        "formal_review_rereview_blocked_model_unavailable:formal_round_2"
    ]


def test_finalizer_captures_and_pixel_checks_the_html_view(
    tmp_path: Path,
    monkeypatch,
) -> None:
    conn = _prepared_database(tmp_path)
    _seed_persisted_formal_review_rounds(conn, tmp_path, monkeypatch)

    def fake_capture(url: str, out_path: Path, **_: object) -> ScreenshotResult:
        image = Image.new("RGB", (1200, 1600), "#f7f7f5")
        draw = ImageDraw.Draw(image)
        draw.rectangle((80, 80, 1120, 260), fill="#202124")
        draw.rectangle((80, 320, 900, 360), fill="#6b7280")
        image.save(out_path)
        return ScreenshotResult(url, str(out_path), 1200, 1600, True, None, None)

    monkeypatch.setattr(
        "getinfo.dossiers.golden_runtime.capture_chrome_screenshot",
        fake_capture,
    )

    result = finalize_golden_dossier_run(
        conn,
        run_id="golden_live_run",
        case_id="kernel_design_autoresearch",
        dossier_id="dossier_live",
        artifact_dir=tmp_path / "golden-run",
        config_path=ROOT / "config" / "golden-dossiers.yaml",
    )

    assert result["manifest"]["reviews"]["visual"] == [
        {"round": 1, "status": "pass", "critical_blockers": []}
    ]
    assert result["producer_diagnostics"]["visual_review"]["receipts_written"] == 1
    screenshot = Path(result["producer_diagnostics"]["visual_review"]["screenshot_path"])
    assert screenshot.is_file()
    assert result["producer_diagnostics"]["visual_review"]["pixel_variance"] > 0


def test_finalizer_does_not_issue_visual_receipt_for_blank_capture(
    tmp_path: Path,
    monkeypatch,
) -> None:
    conn = _prepared_database(tmp_path)
    _seed_persisted_formal_review_rounds(conn, tmp_path, monkeypatch)

    def fake_capture(url: str, out_path: Path, **_: object) -> ScreenshotResult:
        Image.new("RGB", (1200, 1600), "white").save(out_path)
        return ScreenshotResult(url, str(out_path), 1200, 1600, True, None, None)

    monkeypatch.setattr(
        "getinfo.dossiers.golden_runtime.capture_chrome_screenshot",
        fake_capture,
    )

    result = finalize_golden_dossier_run(
        conn,
        run_id="golden_live_run",
        case_id="kernel_design_autoresearch",
        dossier_id="dossier_live",
        artifact_dir=tmp_path / "golden-run",
        config_path=ROOT / "config" / "golden-dossiers.yaml",
    )

    assert result["manifest"]["reviews"]["visual"] == []
    assert result["producer_diagnostics"]["visual_review"]["receipts_written"] == 0
    assert result["producer_diagnostics"]["visual_review"]["blocked"] == [
        "visual_capture_blank"
    ]
