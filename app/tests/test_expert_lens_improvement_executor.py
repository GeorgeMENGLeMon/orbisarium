from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from pathlib import Path
from typing import Any

import pytest

from getinfo.collectors.common import ensure_runtime_source, insert_raw_normalized_event
from getinfo.intelligence.daily_heavy import (
    _build_expert_lens_improvement_executor,
    _expert_lens_closure_run_id,
    _expert_lens_task_scoped_source_chunks,
    _exploration_task_id,
    _verified_expert_lens_investigation_runs,
)
from getinfo.intelligence.exploration_loop import _legacy_investigation_contract_id
from getinfo.intelligence.expert_lens_depth_loop import _canonical_sha256
from getinfo.intelligence.expert_lens_depth_runner import _state_binding_hmac
from getinfo.investigation.evidence_gain import (
    EvidenceClaim,
    EvidenceSet,
    canonical_source_identity,
)
from getinfo.investigation.loop import (
    GovernedStageReceipt,
    InvestigationContract,
    InvestigationLoop,
    InvestigationRoundOutcome,
    InvestigationSynthesisOutcome,
    load_verified_investigation_journal,
)
from getinfo.storage.sqlite_capsule import init_sqlite


def _profile() -> dict[str, Any]:
    return {
        "id": "minimal_builder_systems_lens",
        "display_name": "Minimal Builder Systems Lens",
        "source_person_id": "person_andrej_karpathy",
        "research_school": "buildable loops",
        "method_priors": ["build the smallest complete loop"],
        "long_horizon_questions": ["What is the smallest falsifiable system?"],
        "required_output_focus": ["minimal experiment"],
        "transfer_patterns": ["concept_to_eval"],
        "evidence_ids": ["src_registered_paper_a", "src_registered_paper_b"],
    }


def _collected_document(document_id: str, source_id: str, index: int) -> dict[str, Any]:
    return {
        "id": document_id,
        "document_id": document_id,
        "lens_id": "minimal_builder_systems_lens",
        "lens_ids": ["minimal_builder_systems_lens"],
        "source_person_id": "person_andrej_karpathy",
        "source_id": source_id,
        "evidence_id": source_id,
        "source_url": f"https://arxiv.org/abs/14{index:02d}.0000{index}",
        "document_type": "paper",
        "trust_tier": "primary",
        "corpus_role": "collected_public_work",
        "method_evidence_eligible": True,
        "primary_source": True,
        "title": f"Verified paper {index}",
        "abstract_or_summary": "A concrete method and controlled evaluation.",
        "text": "A concrete method, controlled baseline, metric, failure trace, and falsifier.",
    }


def _verified_state_loader(**kwargs: Any) -> dict[str, Any]:
    return json.loads(Path(kwargs["path"]).read_text(encoding="utf-8"))


def _write_loop_state(
    path: Path,
    *,
    query: str,
    snapshot_sha256: str = "d" * 64,
) -> None:
    path.write_text(
        json.dumps(
            {
                "state_binding": {
                    "topic_id": "topic_agent_systems",
                    "run_id": "golden_agent_systems",
                    "iteration_id": "iteration_01",
                    "dossier_id": "dossier_agent_systems",
                    "dossier_snapshot_sha256": snapshot_sha256,
                },
                "analysis_artifact": {
                    "next_exploration_tasks": [{"query": query}]
                },
            }
        ),
        encoding="utf-8",
    )


def _context_anchor(evidence_ids: tuple[str, ...]) -> str:
    return hashlib.sha256("\0".join(sorted(evidence_ids)).encode("utf-8")).hexdigest()


def _stage_receipt(
    receipt_id: str,
    *,
    stage: str,
    evidence_ids: tuple[str, ...],
) -> GovernedStageReceipt:
    return GovernedStageReceipt(
        receipt_id=receipt_id,
        stage=stage,
        status="completed",
        provider="openalex",
        model="gpt-5.6-sol",
        external_call_ids=(f"call_{receipt_id}",),
        evidence_ids=evidence_ids,
        cost_usd=0.01,
        fallback_used=False,
        error_type=None,
        context_receipt_sha256=_context_anchor(evidence_ids),
    )


class _SignedJournalBackend:
    def __init__(
        self,
        *,
        evidence: EvidenceSet,
        claim: EvidenceClaim,
        evidence_ids: tuple[str, ...],
    ) -> None:
        self.evidence = evidence
        self.claim = claim
        self.evidence_ids = evidence_ids
        self.round_calls = 0
        self.synthesis_calls = 0

    def investigate_round(self, **_kwargs: Any) -> InvestigationRoundOutcome:
        self.round_calls += 1
        return InvestigationRoundOutcome(
            status="completed",
            evidence=self.evidence,
            critic_receipt=_stage_receipt(
                "critic_signed_closure",
                stage="critic",
                evidence_ids=self.evidence_ids,
            ),
            next_questions=(),
            converged=True,
            tool_receipts=(),
            model_receipts=(),
            child_task_ids=(),
            cost_usd=0.01,
            wall_seconds=0.01,
        )

    def synthesize(self, **_kwargs: Any) -> InvestigationSynthesisOutcome:
        self.synthesis_calls += 1
        return InvestigationSynthesisOutcome(
            status="completed",
            receipt=_stage_receipt(
                "synthesis_signed_closure",
                stage="synthesis",
                evidence_ids=self.evidence_ids,
            ),
            final_claims=(self.claim,),
            unresolved_gaps=(),
            summary="The provider-backed primary source resolves the bounded claim.",
            next_questions=(),
            child_task_ids=(),
        )


def _materialize_signed_closure_checkpoint(
    tmp_path: Path,
    *,
    integrity_key: bytes,
) -> dict[str, Any]:
    artifact_root = tmp_path / "artifacts"
    artifact_root.mkdir(parents=True)
    db_path = tmp_path / "signed-closure.sqlite"
    init_sqlite(db_path)
    conn = sqlite3.connect(db_path)
    topic_id = "topic_agent_systems"
    parent_run_id = "golden_agent_systems"
    iteration_id = "iteration_01"
    dossier_id = "dossier_agent_systems"
    snapshot_sha256 = "d" * 64
    query = "Which primary evidence resolves the trajectory claim?"
    closure_run_id = _expert_lens_closure_run_id(parent_run_id, iteration_id)
    task_id = _exploration_task_id(
        topic_id, "cross_source_validation", query
    )
    closure_dir = (
        artifact_root
        / "expert-lens-loop-improvements"
        / f"iteration-{hashlib.sha256(iteration_id.encode('utf-8')).hexdigest()[:24]}"
    )
    closure_dir.mkdir(parents=True)
    conn.execute(
        """
        INSERT INTO research_topics
          (id, title, status, priority, raw_json, created_at, updated_at)
        VALUES (?, 'Agent Systems', 'active', 'p0', '{}', 'now', 'now')
        """,
        (topic_id,),
    )
    task_payload = {
        "query": query,
        "task_type": "cross_source_validation",
        "generated_by": "expert_lens_depth_improvement",
        "origin_run_id": closure_run_id,
        "parent_run_id": parent_run_id,
        "source_iteration_id": iteration_id,
        "source_depth_task_id": "depth_loop_loop_closure",
        "dossier_id": dossier_id,
        "dossier_snapshot_sha256": snapshot_sha256,
    }
    conn.execute(
        """
        INSERT INTO exploration_tasks
          (id, topic_id, parent_hypothesis_id, task_type, status, priority,
           privacy_scope, query, rationale, task_json, created_at, updated_at)
        VALUES (?, ?, NULL, 'cross_source_validation', 'completed', 'p0',
                'public', ?, 'Signed closure checkpoint', ?, 'now', 'now')
        """,
        (task_id, topic_id, query, json.dumps(task_payload, sort_keys=True)),
    )
    ensure_runtime_source(
        conn,
        source_id="src_deep_research_agent",
        name="Deep Research Agent",
        source_type="deep_research_agent",
        platform="getinformation",
        collector="deep_research_exploration_loop",
        status="active",
        tier=1,
    )
    source_url = "https://example.org/primary-agent-trajectory-study"
    source_text = (
        "A primary controlled study binds the agent trajectory to the current "
        "dossier snapshot and reports a falsifiable intervention result."
    )
    raw_id, normalized_id = insert_raw_normalized_event(
        conn,
        source_id="src_deep_research_agent",
        url=source_url,
        title="Primary agent trajectory study",
        normalized={
            "title": "Primary agent trajectory study",
            "summary": source_text,
            "exploration_task_id": task_id,
            "exploration_run_id": closure_run_id,
            "provider": "openalex",
            "source_type": "paper_index",
            "privacy_level": "public",
            "layer": "fact",
        },
        raw_payload={"result": {"provider": "openalex", "url": source_url}},
        provenance={
            "collector": "deep_research_agent",
            "provider": "openalex",
            "run_id": closure_run_id,
            "task_id": task_id,
        },
        canonical_url=source_url,
        event_key=f"{closure_run_id}:{task_id}:primary",
    )
    conn.execute(
        """
        INSERT INTO source_documents
          (id, normalized_event_id, raw_event_id, source_url, title, source_type,
           privacy_scope, license_status, extraction_method, original_artifact_id,
           original_path, raw_json, created_at, updated_at)
        VALUES ('doc_signed_closure', ?, ?, ?, 'Primary agent trajectory study',
                'paper', 'public', 'private_review_required', 'markdown_artifact',
                NULL, NULL, '{}', 'now', 'now')
        """,
        (normalized_id, raw_id, source_url),
    )
    conn.execute(
        """
        INSERT INTO document_chunks
          (id, document_id, chunk_index, block_ids_json, text, char_count,
           content_hash, raw_json, created_at)
        VALUES ('chunk_signed_closure', 'doc_signed_closure', 0, '[]', ?, ?,
                'hash-signed-closure', '{}', 'now')
        """,
        (source_text, len(source_text)),
    )

    source = canonical_source_identity(
        {
            "url": source_url,
            "source_type": "paper_index",
            "provider": "openalex",
            "evidence_id": normalized_id,
            "raw": {
                "identity_verification": {
                    "authority": "operator_verified",
                    "verified": True,
                    "source_family": "paper_index",
                    "source_family_verified": True,
                }
            },
        }
    )
    claim = EvidenceClaim(
        claim_id="claim_signed_closure",
        normalized_proposition="The primary intervention resolves the trajectory claim.",
        claim_type="fact",
        supporting_evidence_ids=(normalized_id,),
        contradicting_evidence_ids=(),
        confidence=0.9,
        unresolved_gaps=(),
    )
    initial_evidence = EvidenceSet(
        sources=(),
        claims=(),
        contradictions=(),
        critical_gaps=("missing_primary_evidence",),
        blackboard_anchor="bb_initial",
        context_anchor=_context_anchor(()),
    )
    final_evidence = EvidenceSet(
        sources=(source,),
        claims=(claim,),
        contradictions=(),
        critical_gaps=(),
        blackboard_anchor="bb_final",
        context_anchor=_context_anchor((normalized_id,)),
    )
    backend = _SignedJournalBackend(
        evidence=final_evidence,
        claim=claim,
        evidence_ids=(normalized_id,),
    )
    task_for_contract = {
        "id": task_id,
        "topic_id": topic_id,
        "task_type": "cross_source_validation",
        "query": query,
        "task_json": json.dumps(task_payload, sort_keys=True),
    }
    contract = InvestigationContract(
        contract_id=_legacy_investigation_contract_id(task_for_contract),
        dossier_id=dossier_id,
        objective="Resolve the trajectory claim with primary evidence.",
        initial_questions=(query,),
        minimum_independent_sources=1,
        minimum_verified_source_families=1,
        zero_gain_patience=1,
        max_rounds_budget=1,
        max_wall_seconds=60.0,
        max_cost_usd=1.0,
    )
    receipt = InvestigationLoop(
        backend=backend,
        state_dir=closure_dir / "investigation-harness" / task_id / "loop",
        integrity_key=integrity_key,
    ).run(dossier_id, contract, initial_evidence=initial_evidence)
    assert receipt.status == "completed_validated"
    assert backend.round_calls == 1
    assert backend.synthesis_calls == 1
    assert load_verified_investigation_journal(
        receipt.journal_path, integrity_key=integrity_key
    ).to_dict() == receipt.to_dict()
    conn.execute(
        """
        INSERT INTO exploration_runs
          (id, run_id, task_id, topic_id, status, source_mode,
           result_raw_event_id, result_normalized_event_id, started_at,
           finished_at, raw_json)
        VALUES (?, ?, ?, ?, 'completed', 'multi_round_provider_router', ?, ?,
                'now', 'now', ?)
        """,
        (
            f"exploration_run_{task_id}",
            closure_run_id,
            task_id,
            topic_id,
            raw_id,
            normalized_id,
            json.dumps(
                {
                    "inserted_normalized_ids": [normalized_id],
                    "investigation_receipt": receipt.to_dict(),
                },
                sort_keys=True,
            ),
        ),
    )
    conn.commit()

    state_binding = {
        "run_id": parent_run_id,
        "execution_run_id": f"{parent_run_id}_01",
        "iteration_id": iteration_id,
        "topic_id": topic_id,
        "dossier_id": dossier_id,
        "dossier_snapshot_sha256": snapshot_sha256,
    }
    analysis_artifact = {
        "next_exploration_tasks": [
            {"query": query, "task_type": "cross_source_validation"}
        ]
    }
    state_attestation = {
        "schema_version": 1,
        "state_binding": state_binding,
        "analysis_artifact_sha256": _canonical_sha256(analysis_artifact),
    }
    state = {
        "state_binding": state_binding,
        "state_binding_hmac_sha256": _state_binding_hmac(
            integrity_key, state_binding
        ),
        "state_attestation": state_attestation,
        "state_attestation_hmac_sha256": _state_binding_hmac(
            integrity_key, state_attestation
        ),
        "analysis_artifact": analysis_artifact,
    }
    state_path = artifact_root / "signed-iteration-state.json"
    state_path.write_text(
        json.dumps(state, ensure_ascii=False, sort_keys=True), encoding="utf-8"
    )
    conn.close()
    return {
        "db_path": db_path,
        "artifact_root": artifact_root,
        "closure_dir": closure_dir,
        "state_path": state_path,
        "journal_path": Path(receipt.journal_path),
        "receipt": receipt,
        "task_id": task_id,
        "topic_id": topic_id,
        "parent_run_id": parent_run_id,
        "iteration_id": iteration_id,
        "dossier_id": dossier_id,
        "snapshot_sha256": snapshot_sha256,
        "normalized_id": normalized_id,
    }


def test_daily_heavy_improvement_executor_persists_only_real_new_corpus_evidence(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "expert-improvement.sqlite"
    init_sqlite(db_path)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    current_documents = [
        {
            "id": "existing_doc",
            "document_id": "existing_doc",
            "lens_id": "minimal_builder_systems_lens",
            "source_person_id": "person_andrej_karpathy",
            "source_id": "src_existing",
            "source_url": "https://karpathy.ai/",
            "document_type": "homepage",
            "trust_tier": "official",
            "corpus_role": "collected_public_work",
            "method_evidence_eligible": True,
            "primary_source": True,
            "title": "Existing document",
            "abstract_or_summary": "Existing evidence.",
            "text": "Existing evidence with a complete loop.",
        }
    ]
    collected = [
        *current_documents,
        _collected_document("paper_doc_a", "src_registered_paper_a", 1),
        _collected_document("paper_doc_b", "src_registered_paper_b", 2),
    ]

    def fake_collect(**_kwargs: Any) -> dict[str, Any]:
        return {
            "status": "pass",
            "expert_corpus_documents": collected,
            "expert_idea_signatures": [],
            "fetched_document_count": 2,
            "failures": [],
        }

    def fail_if_openalex_used(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        raise AssertionError("registered primary papers should satisfy the repair before OpenAlex")

    executor = _build_expert_lens_improvement_executor(
        conn=conn,
        profiles=[_profile()],
        collect_documents=fake_collect,
        expand_openalex=fail_if_openalex_used,
    )
    result = executor(
        evaluation={
            "next_loop_tasks": [
                {
                    "task_id": "depth_loop_expert_corpus_coverage",
                    "dimension": "expert_corpus_coverage",
                    "blockers": [
                        "insufficient_expert_corpus:minimal_builder_systems_lens"
                    ],
                },
                {
                    "task_id": "depth_loop_loop_closure",
                    "dimension": "loop_closure",
                },
            ]
        },
        signal_context={"title": "Kernel design agents"},
        expert_corpus_documents=current_documents,
        source_document_chunks=[],
        idea_signatures=[],
        artifact_dir=tmp_path,
        run_id="executor_test",
        iteration_id="iteration_01",
    )

    assert result["status"] == "completed"
    assert result["completed_task_ids"] == ["depth_loop_expert_corpus_coverage"]
    assert set(result["new_evidence_ids"]) == {"paper_doc_a", "paper_doc_b"}
    assert result["receipts"][0]["status"] == "validated"
    bundle_path = Path(result["receipts"][0]["evidence_bundle_path"])
    bundle_bytes = bundle_path.read_bytes()
    assert hashlib.sha256(bundle_bytes).hexdigest() == result["receipts"][0][
        "evidence_bundle_sha256"
    ]
    bundle = json.loads(bundle_bytes)
    assert bundle["status"] == "completed_validated"
    assert set(bundle["evidence_ids"]) == {"paper_doc_a", "paper_doc_b"}
    persisted = conn.execute(
        "SELECT id, document_type, raw_json FROM expert_corpus_documents ORDER BY id"
    ).fetchall()
    assert [row[0] for row in persisted] == ["existing_doc", "paper_doc_a", "paper_doc_b"]
    conn.close()


def test_daily_heavy_improvement_executor_blocks_when_sources_add_no_evidence(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "expert-improvement-blocked.sqlite"
    init_sqlite(db_path)
    conn = sqlite3.connect(db_path)
    current_documents = [_collected_document("paper_doc_a", "src_registered_paper_a", 1)]

    executor = _build_expert_lens_improvement_executor(
        conn=conn,
        profiles=[_profile()],
        collect_documents=lambda **_kwargs: {
            "status": "partial",
            "expert_corpus_documents": current_documents,
            "expert_idea_signatures": [],
            "failures": [{"status": "failed", "error_type": "TimeoutError"}],
        },
        expand_openalex=lambda *_args, **_kwargs: {
            "status": "partial",
            "expert_corpus_documents": current_documents,
            "expert_idea_signatures": [],
            "failures": [{"status": "failed_openalex_fetch", "error_type": "HTTPError"}],
        },
    )
    result = executor(
        evaluation={
            "next_loop_tasks": [
                {
                    "task_id": "depth_loop_expert_corpus_coverage",
                    "dimension": "expert_corpus_coverage",
                    "blockers": [
                        "insufficient_expert_corpus:minimal_builder_systems_lens"
                    ],
                }
            ]
        },
        signal_context={"title": "Kernel design agents"},
        expert_corpus_documents=current_documents,
        source_document_chunks=[],
        idea_signatures=[],
        artifact_dir=tmp_path,
        run_id="executor_blocked_test",
        iteration_id="iteration_01",
    )

    assert result["status"] == "blocked"
    assert result["new_evidence_ids"] == []
    assert result["receipts"] == []
    assert result["metadata"]["collection_failures"]
    assert result["metadata"]["openalex_failures"]
    conn.close()


def test_daily_heavy_improvement_executor_closes_loop_with_new_grounded_chunk(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "expert-loop-closure.sqlite"
    init_sqlite(db_path)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        INSERT INTO research_topics
          (id, title, status, priority, raw_json, created_at, updated_at)
        VALUES ('topic_agent_systems', 'Agent Systems', 'active', 'p0', '{}', 'now', 'now')
        """
    )
    conn.commit()

    state_path = tmp_path / "iteration-state.json"
    state_path.write_text(
        json.dumps(
                {
                    "state_binding": {
                        "topic_id": "topic_agent_systems",
                        "run_id": "golden_agent_systems",
                        "iteration_id": "iteration_01",
                        "dossier_id": "dossier_agent_systems",
                        "dossier_snapshot_sha256": "d" * 64,
                    },
                "analysis_artifact": {
                    "next_exploration_tasks": [
                        {
                            "task": "Find controlled evidence that separates binding validation from grounded revision.",
                            "operator_ids": ["agent_trajectory_operator"],
                        }
                    ]
                },
            }
        ),
        encoding="utf-8",
    )

    def fake_schedule(_conn: sqlite3.Connection, **kwargs: Any) -> dict[str, Any]:
        assert kwargs["generated_by"] == "expert_lens_depth_improvement"
        assert kwargs["topic_ids"] == ("topic_agent_systems",)
        _conn.execute(
            "UPDATE exploration_tasks SET status='queued' WHERE topic_id='topic_agent_systems'"
        )
        _conn.commit()
        return {"status": "pass", "queued_count": 1}

    def fake_exploration(_conn: sqlite3.Connection, **kwargs: Any) -> dict[str, Any]:
        assert kwargs["require_queued"] is True
        assert kwargs["ai_mode"] == "dynamic"
        source_url = "https://example.org/agent-binding-study"
        new_text = (
            "A controlled agent study independently varies pre-dispatch argument binding "
            "checks and post-observation grounding checks under matched budgets."
        )
        task_id = _conn.execute(
            "SELECT id FROM exploration_tasks WHERE topic_id='topic_agent_systems'"
        ).fetchone()[0]
        ensure_runtime_source(
            _conn,
            source_id="src_new_loop",
            name="New loop evidence",
            source_type="paper_index",
            platform="test",
            collector="deep_research_exploration_loop",
            status="active",
            tier=1,
        )
        raw_event_id, normalized_event_id = insert_raw_normalized_event(
            _conn,
            source_id="src_new_loop",
            url=source_url,
            title="Agent binding study",
            normalized={
                "title": "Agent binding study",
                "summary": new_text,
                "exploration_task_id": task_id,
                "source_type": "paper_index",
                "provider": "openalex",
                "exploration_run_id": kwargs["run_id"],
                "privacy_level": "public",
                "layer": "fact",
            },
            raw_payload={"fixture": True},
            provenance={
                "collector": "deep_research_agent",
                "provider": "openalex",
                "run_id": kwargs["run_id"],
                "task_id": task_id,
            },
            canonical_url=source_url,
            event_key=source_url,
        )
        _conn.execute(
            """
            INSERT INTO topic_evidence
              (id, topic_id, evidence_type, ref_id, source_id, evidence_url, strength,
               layer, privacy_level, observed_at, raw_json)
            VALUES ('te_new_loop', 'topic_agent_systems', 'normalized_event', ?,
                    'src_new_loop', ?, 94, 'fact', 'public', 'now', '{}')
            """,
            (normalized_event_id, source_url),
        )
        _conn.execute(
            """
            INSERT INTO source_documents
              (id, normalized_event_id, raw_event_id, source_url, title, source_type,
               privacy_scope, license_status, extraction_method, original_artifact_id,
               original_path, raw_json, created_at, updated_at)
            VALUES ('doc_new_loop', ?, ?, ?, 'Agent binding study', 'paper',
                    'public', 'private_review_required', 'markdown_artifact', NULL, NULL, '{}',
                    'now', 'now')
            """,
            (normalized_event_id, raw_event_id, source_url),
        )
        _conn.execute(
            """
            INSERT INTO document_chunks
              (id, document_id, chunk_index, block_ids_json, text, char_count,
               content_hash, raw_json, created_at)
            VALUES ('chunk_new_loop', 'doc_new_loop', 0, '[]', ?, ?,
                    'hash-new-loop', '{}', 'now')
            """,
            (new_text, len(new_text)),
        )
        _conn.execute(
            "UPDATE exploration_tasks SET status='completed' WHERE topic_id='topic_agent_systems'"
        )
        _conn.commit()
        return {
            "status": "pass",
            "completed": 1,
            "newly_completed_count": 1,
            "investigation_receipts": [
                {
                    "receipt_id": "investigation_new_loop",
                    "status": "completed_validated",
                    "new_evidence_ids": ["provider_evidence_new_loop"],
                }
            ],
        }

    executor = _build_expert_lens_improvement_executor(
        conn=conn,
        profiles=[_profile()],
        schedule_backlog=fake_schedule,
        run_exploration=fake_exploration,
        ground_documents=lambda *_args, **_kwargs: {"status": "pass", "document_count": 1},
        verify_iteration_state=_verified_state_loader,
        load_verified_investigations=lambda _conn, **_kwargs: [
            {
                "task_id": _conn.execute(
                    "SELECT id FROM exploration_tasks WHERE topic_id='topic_agent_systems'"
                ).fetchone()[0],
                "receipt_id": "investigation_new_loop",
                "result_normalized_event_id": _conn.execute(
                    "SELECT id FROM normalized_events WHERE canonical_url=?",
                    ("https://example.org/agent-binding-study",),
                ).fetchone()[0],
                "inserted_normalized_event_ids": [
                    _conn.execute(
                        "SELECT id FROM normalized_events WHERE canonical_url=?",
                        ("https://example.org/agent-binding-study",),
                    ).fetchone()[0]
                ],
            }
        ],
        ai_mode="dynamic",
    )
    result = executor(
        evaluation={
            "next_loop_tasks": [
                {
                    "task_id": "depth_loop_loop_closure",
                    "dimension": "loop_closure",
                }
            ]
        },
        signal_context={
            "topic_id": "topic_agent_systems",
            "title": "Agent Systems",
            "dossier_id": "dossier_agent_systems",
            "dossier_snapshot_sha256": "d" * 64,
        },
        iteration_result={"state_path": str(state_path)},
        expert_corpus_documents=[],
        source_document_chunks=[],
        idea_signatures=[],
        artifact_dir=tmp_path,
        run_id="golden_agent_systems",
        iteration_id="iteration_01",
    )

    assert result["status"] == "completed"
    assert result["completed_task_ids"] == ["depth_loop_loop_closure"]
    assert result["new_evidence_ids"] == ["chunk_new_loop"]
    assert result["receipts"][0]["status"] == "validated"
    assert result["metadata"]["investigation_receipt_ids"] == [
        "investigation_new_loop"
    ]
    assert Path(result["receipts"][0]["evidence_bundle_path"]).exists()
    conn.close()


def test_daily_heavy_improvement_executor_rejects_cross_topic_loop_state(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "expert-loop-cross-topic.sqlite"
    init_sqlite(db_path)
    conn = sqlite3.connect(db_path)
    state_path = tmp_path / "cross-topic-state.json"
    state_path.write_text(
        json.dumps(
            {
                "state_binding": {"topic_id": "topic_other"},
                "analysis_artifact": {
                    "next_exploration_tasks": [{"task": "Find evidence."}]
                },
            }
        ),
        encoding="utf-8",
    )
    executor = _build_expert_lens_improvement_executor(
        conn=conn,
        profiles=[_profile()],
        verify_iteration_state=_verified_state_loader,
    )
    result = executor(
        evaluation={
            "next_loop_tasks": [
                {"task_id": "depth_loop_loop_closure", "dimension": "loop_closure"}
            ]
        },
        signal_context={"topic_id": "topic_agent_systems", "title": "Agent Systems"},
        iteration_result={"state_path": str(state_path)},
        expert_corpus_documents=[],
        source_document_chunks=[],
        idea_signatures=[],
        artifact_dir=tmp_path,
        run_id="golden_agent_systems",
        iteration_id="iteration_01",
    )

    assert result["status"] == "blocked"
    assert result["metadata"]["blocked_reason"] == "iteration_topic_binding_mismatch"
    conn.close()


def test_daily_heavy_loop_closure_does_not_overwrite_task_owned_by_another_run(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "expert-loop-owner-conflict.sqlite"
    init_sqlite(db_path)
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        INSERT INTO research_topics
          (id, title, status, priority, raw_json, created_at, updated_at)
        VALUES ('topic_agent_systems', 'Agent Systems', 'active', 'p0', '{}', 'now', 'now')
        """
    )
    query = "Find independent evidence for the same agent claim."
    conn.execute(
        """
        INSERT INTO exploration_tasks
          (id, topic_id, parent_hypothesis_id, task_type, status, priority,
           privacy_scope, query, rationale, task_json, created_at, updated_at)
        VALUES ('task_owned_elsewhere', 'topic_agent_systems', NULL,
                'cross_source_validation', 'running', 'p0', 'public', ?,
                'Existing owner', ?, 'now', 'now')
        """,
        (
            query,
            json.dumps(
                {
                    "generated_by": "expert_lens_depth_improvement",
                    "origin_run_id": "other_run",
                    "source_iteration_id": "other_iteration",
                },
                sort_keys=True,
            ),
        ),
    )
    conn.commit()
    state_path = tmp_path / "owner-state.json"
    state_path.write_text(
        json.dumps(
            {
                "state_binding": {
                    "topic_id": "topic_agent_systems",
                    "run_id": "golden_agent_systems",
                    "dossier_id": "dossier_agent_systems",
                        "dossier_snapshot_sha256": "d" * 64,
                },
                "analysis_artifact": {
                    "next_exploration_tasks": [{"query": query}]
                },
            }
        ),
        encoding="utf-8",
    )
    schedule_called = False

    def fail_if_scheduled(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        nonlocal schedule_called
        schedule_called = True
        raise AssertionError("foreign-owned task must not be scheduled")

    executor = _build_expert_lens_improvement_executor(
        conn=conn,
        profiles=[_profile()],
        verify_iteration_state=_verified_state_loader,
        schedule_backlog=fail_if_scheduled,
    )
    result = executor(
        evaluation={
            "next_loop_tasks": [
                {"task_id": "depth_loop_loop_closure", "dimension": "loop_closure"}
            ]
        },
        signal_context={
            "topic_id": "topic_agent_systems",
            "dossier_id": "dossier_agent_systems",
            "dossier_snapshot_sha256": "snapshot-agent-systems",
        },
        iteration_result={"state_path": str(state_path)},
        expert_corpus_documents=[],
        source_document_chunks=[],
        idea_signatures=[],
        artifact_dir=tmp_path,
        run_id="golden_agent_systems",
        iteration_id="iteration_01",
    )

    assert result["status"] == "blocked"
    assert result["metadata"]["blocked_reason"] == "loop_exploration_task_owned_by_other_run"
    assert schedule_called is False
    stored = json.loads(
        conn.execute(
            "SELECT task_json FROM exploration_tasks WHERE id='task_owned_elsewhere'"
        ).fetchone()[0]
    )
    assert stored["origin_run_id"] == "other_run"
    assert stored["source_iteration_id"] == "other_iteration"
    conn.close()


def test_daily_heavy_loop_closure_recovers_same_iteration_completed_task(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "expert-loop-recovery.sqlite"
    init_sqlite(db_path)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        INSERT INTO research_topics
          (id, title, status, priority, raw_json, created_at, updated_at)
        VALUES ('topic_agent_systems', 'Agent Systems', 'active', 'p0', '{}', 'now', 'now')
        """
    )
    conn.commit()
    query = "Recover the validated task without another provider call."
    task_id = _exploration_task_id(
        "topic_agent_systems", "cross_source_validation", query
    )
    closure_run_id = _expert_lens_closure_run_id(
        "golden_agent_systems", "iteration_01"
    )
    conn.execute(
        """
        INSERT INTO exploration_tasks
          (id, topic_id, parent_hypothesis_id, task_type, status, priority,
           privacy_scope, query, rationale, task_json, created_at, updated_at)
        VALUES (?, 'topic_agent_systems', NULL, 'cross_source_validation',
                'completed', 'p0', 'public', ?, 'Recovered task', ?, 'now', 'now')
        """,
        (
            task_id,
            query,
            json.dumps(
                {
                    "query": query,
                    "task_type": "cross_source_validation",
                    "generated_by": "expert_lens_depth_improvement",
                        "origin_run_id": closure_run_id,
                        "parent_run_id": "golden_agent_systems",
                    "source_iteration_id": "iteration_01",
                    "source_depth_task_id": "depth_loop_loop_closure",
                    "dossier_id": "dossier_agent_systems",
                    "dossier_snapshot_sha256": "d" * 64,
                },
                sort_keys=True,
            ),
        ),
    )
    conn.commit()
    state_path = tmp_path / "recovery-state.json"
    state_path.write_text(
        json.dumps(
            {
                    "state_binding": {
                        "topic_id": "topic_agent_systems",
                        "run_id": "golden_agent_systems",
                        "iteration_id": "iteration_01",
                        "dossier_id": "dossier_agent_systems",
                        "dossier_snapshot_sha256": "d" * 64,
                    },
                "analysis_artifact": {
                    "next_exploration_tasks": [{"query": query}]
                },
            }
        ),
        encoding="utf-8",
    )
    calls = {"schedule": 0, "explore": 0}

    def recover_schedule(_conn: sqlite3.Connection, **_kwargs: Any) -> dict[str, Any]:
        calls["schedule"] += 1
        assert _kwargs["run_id"] != "golden_agent_systems"
        assert _kwargs["origin_run_id"] == _kwargs["run_id"]
        task = _conn.execute(
            "SELECT id, task_json FROM exploration_tasks WHERE topic_id='topic_agent_systems'"
        ).fetchone()
        task_json = json.loads(task["task_json"])
        return {"status": "pass", "queued_count": 0, "task_json": task_json}

    def recover_exploration(_conn: sqlite3.Connection, **kwargs: Any) -> dict[str, Any]:
        calls["explore"] += 1
        assert kwargs["run_id"] != "golden_agent_systems"
        assert kwargs["origin_run_id"] == kwargs["run_id"]
        assert kwargs["max_wall_seconds"] <= 17
        return {
            "status": "pass",
            "newly_completed_count": 0,
            "recovered_validated_receipt_count": 1,
            "investigation_receipts": [],
        }

    def recovered_investigations(
        _conn: sqlite3.Connection, **kwargs: Any
    ) -> list[dict[str, Any]]:
        task_id = kwargs["task_ids"][0]
        return [
            {
                "task_id": task_id,
                "receipt_id": "investigation_recovered",
                "result_normalized_event_id": "ne_recovered",
                "inserted_normalized_event_ids": ["ne_recovered"],
            }
        ]

    executor = _build_expert_lens_improvement_executor(
        conn=conn,
        profiles=[_profile()],
        verify_iteration_state=_verified_state_loader,
        schedule_backlog=recover_schedule,
        run_exploration=recover_exploration,
        ground_documents=lambda *_args, **_kwargs: {"status": "pass"},
        load_verified_investigations=recovered_investigations,
        load_exploration_chunks=lambda _conn, **kwargs: [
            {
                "chunk_id": "chunk_recovered",
                "document_id": "doc_recovered",
                "normalized_event_id": "ne_recovered",
                "exploration_task_id": kwargs["task_ids"][0],
                "source_url": "https://example.org/recovered",
                "title": "Recovered evidence",
                "text": "A recovered, task-bound public source with a falsifiable result.",
                "source_type": "http_fetch",
                "raw_event_id": "raw_recovered",
                "normalized_raw_event_id": "raw_recovered",
                "source_collector": "deep_research_exploration_loop",
                "source_status": "active",
                "provenance_collector": "deep_research_agent",
                "provider": "openalex",
                "provenance_run_id": closure_run_id,
                "normalized_run_id": closure_run_id,
                "extraction_method": "markdown_artifact",
            }
        ],
    )
    result = executor(
        evaluation={
            "next_loop_tasks": [
                {"task_id": "depth_loop_loop_closure", "dimension": "loop_closure"}
            ]
        },
        signal_context={
            "topic_id": "topic_agent_systems",
            "dossier_id": "dossier_agent_systems",
            "dossier_snapshot_sha256": "d" * 64,
        },
        iteration_result={"state_path": str(state_path)},
        expert_corpus_documents=[],
        source_document_chunks=[],
        idea_signatures=[],
        artifact_dir=tmp_path,
        run_id="golden_agent_systems",
        iteration_id="iteration_01",
        remaining_wall_seconds=17,
    )

    assert result["status"] == "completed"
    assert result["new_evidence_ids"] == ["chunk_recovered"]
    assert result["metadata"]["investigation_receipt_ids"] == [
        "investigation_recovered"
    ]
    assert calls == {"schedule": 1, "explore": 1}
    conn.close()


def test_task_scoped_chunk_loader_supports_default_sqlite_rows_and_provenance(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "chunk-loader.sqlite"
    init_sqlite(db_path)
    conn = sqlite3.connect(db_path)
    ensure_runtime_source(
        conn,
        source_id="src_deep_research_agent",
        name="Deep Research Agent",
        source_type="deep_research_agent",
        platform="getinformation",
        collector="deep_research_exploration_loop",
        status="active",
        tier=1,
    )
    raw_id, normalized_id = insert_raw_normalized_event(
        conn,
        source_id="src_deep_research_agent",
        url="https://example.org/real-source",
        title="Real source",
        normalized={
            "title": "Real source",
            "summary": "A provider result with production lineage.",
            "exploration_task_id": "task_real",
            "exploration_run_id": "closure_run_real",
            "provider": "openalex",
            "source_type": "paper_index",
        },
        raw_payload={"result": {"provider": "openalex"}},
        provenance={
            "collector": "deep_research_agent",
            "provider": "openalex",
            "run_id": "closure_run_real",
            "task_id": "task_real",
        },
        canonical_url="https://example.org/real-source",
        event_key="real-source",
    )
    conn.execute(
        """
        INSERT INTO source_documents
          (id, normalized_event_id, raw_event_id, source_url, title, source_type,
           privacy_scope, license_status, extraction_method, original_artifact_id,
           original_path, raw_json, created_at, updated_at)
        VALUES ('doc_real', ?, ?, 'https://example.org/real-source', 'Real source',
                'paper', 'public', 'private_review_required', 'markdown_artifact',
                NULL, NULL, '{}', 'now', 'now')
        """,
        (normalized_id, raw_id),
    )
    conn.execute(
        """
        INSERT INTO document_chunks
          (id, document_id, chunk_index, block_ids_json, text, char_count,
           content_hash, raw_json, created_at)
        VALUES ('chunk_real', 'doc_real', 0, '[]',
                'A real provider-backed evidence chunk.', 38, 'hash-real', '{}', 'now')
        """
    )
    conn.commit()

    chunks = _expert_lens_task_scoped_source_chunks(conn, task_ids=["task_real"])

    assert len(chunks) == 1
    assert chunks[0]["chunk_id"] == "chunk_real"
    assert chunks[0]["raw_event_id"] == raw_id
    assert chunks[0]["normalized_raw_event_id"] == raw_id
    assert chunks[0]["provider"] == "openalex"
    assert chunks[0]["source_collector"] == "deep_research_exploration_loop"
    conn.close()


def test_daily_heavy_loop_closure_rejects_fixture_provenance(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "fixture-rejection.sqlite"
    init_sqlite(db_path)
    conn = sqlite3.connect(db_path)
    state_path = tmp_path / "fixture-state.json"
    _write_loop_state(state_path, query="Find independent production evidence.")

    def queue(_conn: sqlite3.Connection, **_kwargs: Any) -> dict[str, Any]:
        _conn.execute("UPDATE exploration_tasks SET status='queued'")
        _conn.commit()
        return {"status": "pass", "queued_count": 1}

    executor = _build_expert_lens_improvement_executor(
        conn=conn,
        profiles=[_profile()],
        verify_iteration_state=_verified_state_loader,
        schedule_backlog=queue,
        run_exploration=lambda *_args, **_kwargs: {"status": "pass"},
        ground_documents=lambda *_args, **_kwargs: {"status": "pass"},
        load_verified_investigations=lambda _conn, **kwargs: [
            {
                "task_id": kwargs["task_ids"][0],
                "receipt_id": "receipt_fixture",
                "result_normalized_event_id": "ne_fixture",
                "inserted_normalized_event_ids": ["ne_fixture"],
            }
        ],
        load_exploration_chunks=lambda _conn, **kwargs: [
            {
                "chunk_id": "chunk_fixture",
                "document_id": "doc_fixture",
                "normalized_event_id": "ne_fixture",
                "exploration_task_id": kwargs["task_ids"][0],
                "source_url": "https://example.org/fixture",
                "title": "Fixture evidence",
                "text": "A fixture must never close a production research loop.",
                "raw_event_id": "raw_fixture",
                "normalized_raw_event_id": "raw_fixture",
                "source_collector": "fixture",
                "source_status": "active",
                "provenance_collector": "fixture",
                "provider": "fixture",
                "provenance_run_id": _expert_lens_closure_run_id(
                    "golden_agent_systems", "iteration_01"
                ),
                "normalized_run_id": _expert_lens_closure_run_id(
                    "golden_agent_systems", "iteration_01"
                ),
                "extraction_method": "fixture",
            }
        ],
    )
    result = executor(
        evaluation={
            "next_loop_tasks": [
                {"task_id": "depth_loop_loop_closure", "dimension": "loop_closure"}
            ]
        },
        signal_context={
            "topic_id": "topic_agent_systems",
            "dossier_id": "dossier_agent_systems",
            "dossier_snapshot_sha256": "d" * 64,
        },
        iteration_result={"state_path": str(state_path)},
        expert_corpus_documents=[],
        source_document_chunks=[],
        idea_signatures=[],
        artifact_dir=tmp_path,
        run_id="golden_agent_systems",
        iteration_id="iteration_01",
    )

    assert result["status"] == "blocked"
    assert (
        result["metadata"]["blocked_reason"]
        == "loop_exploration_produced_no_new_grounded_chunks"
    )
    conn.close()


def test_daily_heavy_loop_closure_rejects_stale_dossier_snapshot_owner(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "stale-dossier.sqlite"
    init_sqlite(db_path)
    conn = sqlite3.connect(db_path)
    query = "Find evidence bound to the current dossier snapshot."
    task_id = _exploration_task_id(
        "topic_agent_systems", "cross_source_validation", query
    )
    closure_run_id = _expert_lens_closure_run_id(
        "golden_agent_systems", "iteration_01"
    )
    conn.execute(
        """
        INSERT INTO exploration_tasks
          (id, topic_id, parent_hypothesis_id, task_type, status, priority,
           privacy_scope, query, rationale, task_json, created_at, updated_at)
        VALUES (?, 'topic_agent_systems', NULL, 'cross_source_validation',
                'candidate', 'p0', 'public', ?, 'Stale snapshot', ?, 'now', 'now')
        """,
        (
            task_id,
            query,
            json.dumps(
                {
                    "query": query,
                    "task_type": "cross_source_validation",
                    "generated_by": "expert_lens_depth_improvement",
                    "origin_run_id": closure_run_id,
                    "parent_run_id": "golden_agent_systems",
                    "source_iteration_id": "iteration_01",
                    "source_depth_task_id": "depth_loop_loop_closure",
                    "dossier_id": "dossier_agent_systems",
                    "dossier_snapshot_sha256": "c" * 64,
                },
                sort_keys=True,
            ),
        ),
    )
    conn.commit()
    state_path = tmp_path / "stale-dossier-state.json"
    _write_loop_state(state_path, query=query, snapshot_sha256="d" * 64)
    schedule_called = False

    def fail_if_scheduled(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        nonlocal schedule_called
        schedule_called = True
        raise AssertionError("stale dossier task must not be scheduled")

    executor = _build_expert_lens_improvement_executor(
        conn=conn,
        profiles=[_profile()],
        verify_iteration_state=_verified_state_loader,
        schedule_backlog=fail_if_scheduled,
    )
    result = executor(
        evaluation={
            "next_loop_tasks": [
                {"task_id": "depth_loop_loop_closure", "dimension": "loop_closure"}
            ]
        },
        signal_context={
            "topic_id": "topic_agent_systems",
            "dossier_id": "dossier_agent_systems",
            "dossier_snapshot_sha256": "d" * 64,
        },
        iteration_result={"state_path": str(state_path)},
        expert_corpus_documents=[],
        source_document_chunks=[],
        idea_signatures=[],
        artifact_dir=tmp_path,
        run_id="golden_agent_systems",
        iteration_id="iteration_01",
    )

    assert result["status"] == "blocked"
    assert result["metadata"]["blocked_reason"] == "loop_exploration_task_binding_mismatch"
    assert schedule_called is False
    conn.close()


def test_daily_heavy_loop_closure_recomputes_absolute_deadline_after_schedule(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "deadline.sqlite"
    init_sqlite(db_path)
    conn = sqlite3.connect(db_path)
    state_path = tmp_path / "deadline-state.json"
    _write_loop_state(state_path, query="Respect the outer deadline.")
    now = [100.0]
    exploration_called = False

    def schedule(_conn: sqlite3.Connection, **_kwargs: Any) -> dict[str, Any]:
        _conn.execute("UPDATE exploration_tasks SET status='queued'")
        _conn.commit()
        now[0] = 106.0
        return {"status": "pass", "queued_count": 1}

    def fail_if_explored(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        nonlocal exploration_called
        exploration_called = True
        raise AssertionError("exploration must not start after the outer deadline")

    executor = _build_expert_lens_improvement_executor(
        conn=conn,
        profiles=[_profile()],
        verify_iteration_state=_verified_state_loader,
        schedule_backlog=schedule,
        run_exploration=fail_if_explored,
        monotonic_clock=lambda: now[0],
    )
    result = executor(
        evaluation={
            "next_loop_tasks": [
                {"task_id": "depth_loop_loop_closure", "dimension": "loop_closure"}
            ]
        },
        signal_context={
            "topic_id": "topic_agent_systems",
            "dossier_id": "dossier_agent_systems",
            "dossier_snapshot_sha256": "d" * 64,
        },
        iteration_result={"state_path": str(state_path)},
        expert_corpus_documents=[],
        source_document_chunks=[],
        idea_signatures=[],
        artifact_dir=tmp_path,
        run_id="golden_agent_systems",
        iteration_id="iteration_01",
        deadline_monotonic=105.0,
        remaining_wall_seconds=5.0,
    )

    assert result["status"] == "blocked"
    assert result["metadata"]["blocked_reason"] == "loop_exploration_deadline_exhausted"
    assert exploration_called is False
    conn.close()


def test_daily_heavy_loop_closure_lease_blocks_second_connection_during_run(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "concurrent-lease.sqlite"
    init_sqlite(db_path)
    first_conn = sqlite3.connect(db_path)
    second_conn = sqlite3.connect(db_path)
    state_path = tmp_path / "concurrent-state.json"
    _write_loop_state(state_path, query="Acquire this task exactly once.")
    second_result: dict[str, Any] = {}

    def queue(_conn: sqlite3.Connection, **_kwargs: Any) -> dict[str, Any]:
        _conn.execute("UPDATE exploration_tasks SET status='queued'")
        _conn.commit()
        return {"status": "pass", "queued_count": 1}

    def second_must_not_schedule(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        raise AssertionError("the second connection must not acquire an active lease")

    second_executor = _build_expert_lens_improvement_executor(
        conn=second_conn,
        profiles=[_profile()],
        verify_iteration_state=_verified_state_loader,
        schedule_backlog=second_must_not_schedule,
    )

    common_payload = {
        "evaluation": {
            "next_loop_tasks": [
                {"task_id": "depth_loop_loop_closure", "dimension": "loop_closure"}
            ]
        },
        "signal_context": {
            "topic_id": "topic_agent_systems",
            "dossier_id": "dossier_agent_systems",
            "dossier_snapshot_sha256": "d" * 64,
        },
        "iteration_result": {"state_path": str(state_path)},
        "expert_corpus_documents": [],
        "source_document_chunks": [],
        "idea_signatures": [],
        "artifact_dir": tmp_path,
        "run_id": "golden_agent_systems",
        "iteration_id": "iteration_01",
    }

    def first_run_exploration(
        _conn: sqlite3.Connection, **kwargs: Any
    ) -> dict[str, Any]:
        _conn.execute(
            """
            UPDATE exploration_runs
            SET status='running', raw_json='{}'
            WHERE run_id=?
            """,
            (kwargs["run_id"],),
        )
        _conn.execute("UPDATE exploration_tasks SET status='running'")
        _conn.commit()
        second_result.update(second_executor(**common_payload))
        return {"status": "pass"}

    first_executor = _build_expert_lens_improvement_executor(
        conn=first_conn,
        profiles=[_profile()],
        verify_iteration_state=_verified_state_loader,
        schedule_backlog=queue,
        run_exploration=first_run_exploration,
        load_verified_investigations=lambda *_args, **_kwargs: [],
    )
    first_result = first_executor(**common_payload)

    assert first_result["status"] == "blocked"
    assert second_result["status"] == "blocked"
    assert (
        second_result["metadata"]["blocked_reason"]
        == "loop_exploration_task_already_running"
    )
    first_conn.close()
    second_conn.close()


def test_verified_closure_accepts_real_signed_journal(tmp_path: Path) -> None:
    integrity_key = b"expert-lens-integration-key-32bytes"
    checkpoint = _materialize_signed_closure_checkpoint(
        tmp_path, integrity_key=integrity_key
    )
    conn = sqlite3.connect(checkpoint["db_path"])

    verified = _verified_expert_lens_investigation_runs(
        conn,
        run_id=_expert_lens_closure_run_id(
            checkpoint["parent_run_id"], checkpoint["iteration_id"]
        ),
        topic_id=checkpoint["topic_id"],
        task_ids=[checkpoint["task_id"]],
        origin_run_id=_expert_lens_closure_run_id(
            checkpoint["parent_run_id"], checkpoint["iteration_id"]
        ),
        iteration_id=checkpoint["iteration_id"],
        expected_dossier_id=checkpoint["dossier_id"],
        expected_dossier_snapshot_sha256=checkpoint["snapshot_sha256"],
        receipt_root=checkpoint["closure_dir"],
        integrity_key=integrity_key,
    )

    assert len(verified) == 1
    assert verified[0]["task_id"] == checkpoint["task_id"]
    assert verified[0]["receipt_id"] == checkpoint["receipt"].receipt_id
    assert verified[0]["receipt_hmac_sha256"] == checkpoint[
        "receipt"
    ].receipt_hmac_sha256
    assert verified[0]["inserted_normalized_event_ids"] == [
        checkpoint["normalized_id"]
    ]
    conn.close()


def test_verified_closure_rejects_tampered_real_journal(tmp_path: Path) -> None:
    integrity_key = b"expert-lens-integration-key-32bytes"
    checkpoint = _materialize_signed_closure_checkpoint(
        tmp_path, integrity_key=integrity_key
    )
    journal_path = checkpoint["journal_path"]
    rows = [
        json.loads(line)
        for line in journal_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    rows[-1]["payload"]["stop_reason"] = "tampered_after_completion"
    journal_path.write_text(
        "\n".join(json.dumps(row, sort_keys=True) for row in rows) + "\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="HMAC mismatch"):
        load_verified_investigation_journal(
            journal_path, integrity_key=integrity_key
        )
    conn = sqlite3.connect(checkpoint["db_path"])

    verified = _verified_expert_lens_investigation_runs(
        conn,
        run_id=_expert_lens_closure_run_id(
            checkpoint["parent_run_id"], checkpoint["iteration_id"]
        ),
        topic_id=checkpoint["topic_id"],
        task_ids=[checkpoint["task_id"]],
        origin_run_id=_expert_lens_closure_run_id(
            checkpoint["parent_run_id"], checkpoint["iteration_id"]
        ),
        iteration_id=checkpoint["iteration_id"],
        expected_dossier_id=checkpoint["dossier_id"],
        expected_dossier_snapshot_sha256=checkpoint["snapshot_sha256"],
        receipt_root=checkpoint["closure_dir"],
        integrity_key=integrity_key,
    )

    assert verified == []
    conn.close()


def test_closure_recovers_signed_checkpoint_without_provider_calls(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    integrity_key = b"expert-lens-integration-key-32bytes"
    checkpoint = _materialize_signed_closure_checkpoint(
        tmp_path, integrity_key=integrity_key
    )
    journal_sha256_before = hashlib.sha256(
        checkpoint["journal_path"].read_bytes()
    ).hexdigest()
    monkeypatch.setenv("GETINFO_HARNESS_INTEGRITY_KEY", integrity_key.hex())
    import getinfo.intelligence.exploration_loop as exploration_module

    def forbidden_provider_call(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("a recovered signed checkpoint must not call a provider or model")

    for name in (
        "_collect_round_results",
        "_ai_evidence_intake",
        "_ai_critique",
        "_ai_synthesis",
    ):
        monkeypatch.setattr(exploration_module, name, forbidden_provider_call)

    conn = sqlite3.connect(checkpoint["db_path"])
    executor = _build_expert_lens_improvement_executor(
        conn=conn,
        profiles=[_profile()],
        integrity_key=integrity_key,
        ground_documents=lambda *_args, **_kwargs: {"status": "pass"},
    )
    result = executor(
        evaluation={
            "next_loop_tasks": [
                {"task_id": "depth_loop_loop_closure", "dimension": "loop_closure"}
            ]
        },
        signal_context={
            "run_id": checkpoint["parent_run_id"],
            "topic_id": checkpoint["topic_id"],
            "dossier_id": checkpoint["dossier_id"],
            "dossier_snapshot_sha256": checkpoint["snapshot_sha256"],
        },
        iteration_result={"state_path": str(checkpoint["state_path"])},
        expert_corpus_documents=[],
        source_document_chunks=[],
        idea_signatures=[],
        artifact_dir=checkpoint["artifact_root"],
        run_id=checkpoint["parent_run_id"],
        iteration_id=checkpoint["iteration_id"],
        deadline_monotonic=time.monotonic() + 60.0,
        remaining_wall_seconds=60.0,
    )

    assert result["status"] == "completed"
    assert result["new_evidence_ids"] == ["chunk_signed_closure"]
    assert result["metadata"]["investigation_receipt_ids"] == [
        checkpoint["receipt"].receipt_id
    ]
    bundle = json.loads(
        Path(result["receipts"][0]["evidence_bundle_path"]).read_text(
            encoding="utf-8"
        )
    )
    assert bundle["schema_version"] == 2
    assert bundle["causal_binding"]["topic_id"] == checkpoint["topic_id"]
    assert bundle["causal_binding"]["dossier_snapshot_sha256"] == checkpoint[
        "snapshot_sha256"
    ]
    assert bundle["causal_binding"]["exploration_task_ids"] == [
        checkpoint["task_id"]
    ]
    assert hashlib.sha256(checkpoint["journal_path"].read_bytes()).hexdigest() == (
        journal_sha256_before
    )
    run_count = conn.execute(
        "SELECT COUNT(*) FROM exploration_runs WHERE run_id=?",
        (
            _expert_lens_closure_run_id(
                checkpoint["parent_run_id"], checkpoint["iteration_id"]
            ),
        ),
    ).fetchone()[0]
    assert run_count == 1
    conn.close()


def test_verified_expert_lens_investigation_runs_binds_signed_journal_to_task(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "verified-investigation.sqlite"
    init_sqlite(db_path)
    conn = sqlite3.connect(db_path)
    query = "Which controlled source resolves the agent trajectory claim?"
    task_id = "task_verified_loop"
    journal_path = tmp_path / "investigation" / "journal.jsonl"
    journal_path.parent.mkdir(parents=True)
    journal_path.write_text("{}\n", encoding="utf-8")
    stored_receipt = {
        "receipt_id": "receipt_verified_loop",
        "journal_path": str(journal_path),
        "status": "completed_validated",
    }
    task_payload = {
        "generated_by": "expert_lens_depth_improvement",
        "origin_run_id": "golden_agent_systems",
        "parent_run_id": "golden_parent",
        "source_iteration_id": "iteration_01",
        "source_depth_task_id": "depth_loop_loop_closure",
        "dossier_id": "dossier_agent_systems",
        "dossier_snapshot_sha256": "d" * 64,
    }
    conn.execute(
        """
        INSERT INTO exploration_tasks
          (id, topic_id, parent_hypothesis_id, task_type, status, priority,
           privacy_scope, query, rationale, task_json, created_at, updated_at)
        VALUES (?, 'topic_agent_systems', NULL, 'cross_source_validation',
                'completed', 'p0', 'public', ?, 'Verified task', ?, 'now', 'now')
        """,
        (task_id, query, json.dumps(task_payload, sort_keys=True)),
    )
    conn.execute(
        """
        INSERT INTO exploration_runs
          (id, run_id, task_id, topic_id, status, source_mode,
           result_normalized_event_id, started_at, finished_at, raw_json)
        VALUES ('run_verified_loop', 'golden_agent_systems', ?,
                'topic_agent_systems', 'completed', 'public', 'ne_verified_loop',
                'now', 'now', ?)
        """,
        (
            task_id,
            json.dumps(
                {
                    "inserted_normalized_ids": ["ne_verified_loop"],
                    "investigation_receipt": stored_receipt,
                },
                sort_keys=True,
            ),
        ),
    )
    conn.commit()

    class Contract:
        contract_id = _legacy_investigation_contract_id(
            {
                "id": task_id,
                "topic_id": "topic_agent_systems",
                "task_type": "cross_source_validation",
                "query": query,
                "task_json": json.dumps(task_payload, sort_keys=True),
            }
        )
        initial_questions = (query,)

    class Receipt:
        receipt_id = "receipt_verified_loop"
        status = "completed_validated"
        completed_task_count = 1
        dossier_id = "dossier_agent_systems"
        receipt_hmac_sha256 = "a" * 64
        contract = Contract()

        def to_dict(self) -> dict[str, Any]:
            return stored_receipt

    loader_calls: list[tuple[Path, bytes]] = []

    def receipt_loader(path: Path, *, integrity_key: bytes) -> Receipt:
        loader_calls.append((path, integrity_key))
        return Receipt()

    verified = _verified_expert_lens_investigation_runs(
        conn,
        run_id="golden_agent_systems",
        topic_id="topic_agent_systems",
        task_ids=[task_id],
        origin_run_id="golden_agent_systems",
        iteration_id="iteration_01",
        expected_dossier_id="dossier_agent_systems",
        expected_dossier_snapshot_sha256="d" * 64,
        receipt_root=tmp_path,
        integrity_key=b"k" * 32,
        receipt_loader=receipt_loader,
    )

    assert verified == [
        {
            "task_id": task_id,
            "receipt_id": "receipt_verified_loop",
            "result_normalized_event_id": "ne_verified_loop",
            "inserted_normalized_event_ids": ["ne_verified_loop"],
            "journal_path": str(journal_path.resolve()),
            "receipt_hmac_sha256": "a" * 64,
        }
    ]
    assert loader_calls == [(journal_path.resolve(), b"k" * 32)]
    conn.close()


def test_daily_heavy_loop_closure_rejects_chunk_outside_verified_run_events(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "expert-loop-event-mismatch.sqlite"
    init_sqlite(db_path)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    state_path = tmp_path / "event-state.json"
    state_path.write_text(
        json.dumps(
            {
                "state_binding": {"topic_id": "topic_agent_systems"},
                "analysis_artifact": {
                    "next_exploration_tasks": [{"query": "Find new event evidence."}]
                },
            }
        ),
        encoding="utf-8",
    )

    def queue(_conn: sqlite3.Connection, **_kwargs: Any) -> dict[str, Any]:
        _conn.execute("UPDATE exploration_tasks SET status='queued'")
        _conn.commit()
        return {"status": "pass", "queued_count": 1}

    executor = _build_expert_lens_improvement_executor(
        conn=conn,
        profiles=[_profile()],
        verify_iteration_state=_verified_state_loader,
        schedule_backlog=queue,
        run_exploration=lambda *_args, **_kwargs: {"status": "pass"},
        ground_documents=lambda *_args, **_kwargs: {"status": "pass"},
        load_verified_investigations=lambda _conn, **kwargs: [
            {
                "task_id": kwargs["task_ids"][0],
                "receipt_id": "receipt_exact_task",
                "result_normalized_event_id": "ne_allowed",
                "inserted_normalized_event_ids": ["ne_allowed"],
            }
        ],
        load_exploration_chunks=lambda _conn, **kwargs: [
            {
                "chunk_id": "chunk_wrong_event",
                "document_id": "doc_wrong_event",
                "normalized_event_id": "ne_other",
                "exploration_task_id": kwargs["task_ids"][0],
                "source_url": "https://example.org/wrong-event",
                "text": "This chunk belongs to another event and must not close the loop.",
            }
        ],
    )
    result = executor(
        evaluation={
            "next_loop_tasks": [
                {"task_id": "depth_loop_loop_closure", "dimension": "loop_closure"}
            ]
        },
        signal_context={"topic_id": "topic_agent_systems"},
        iteration_result={"state_path": str(state_path)},
        expert_corpus_documents=[],
        source_document_chunks=[],
        idea_signatures=[],
        artifact_dir=tmp_path,
        run_id="golden_agent_systems",
        iteration_id="iteration_01",
    )

    assert result["status"] == "blocked"
    assert (
        result["metadata"]["blocked_reason"]
        == "loop_exploration_produced_no_new_grounded_chunks"
    )
    conn.close()


def test_daily_heavy_loop_closure_rejects_receipt_without_exact_task_binding(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "expert-loop-receipt-mismatch.sqlite"
    init_sqlite(db_path)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        INSERT INTO research_topics
          (id, title, status, priority, raw_json, created_at, updated_at)
        VALUES ('topic_agent_systems', 'Agent Systems', 'active', 'p0', '{}', 'now', 'now')
        """
    )
    conn.commit()
    state_path = tmp_path / "receipt-state.json"
    state_path.write_text(
        json.dumps(
            {
                "state_binding": {"topic_id": "topic_agent_systems"},
                "analysis_artifact": {
                    "next_exploration_tasks": [{"query": "Find exact task evidence."}]
                },
            }
        ),
        encoding="utf-8",
    )

    def queue(_conn: sqlite3.Connection, **_kwargs: Any) -> dict[str, Any]:
        _conn.execute("UPDATE exploration_tasks SET status='queued'")
        _conn.commit()
        return {"status": "pass", "queued_count": 1}

    executor = _build_expert_lens_improvement_executor(
        conn=conn,
        profiles=[_profile()],
        verify_iteration_state=_verified_state_loader,
        schedule_backlog=queue,
        run_exploration=lambda *_args, **_kwargs: {
            "status": "pass",
            "newly_completed_count": 1,
            "investigation_receipts": [
                {"receipt_id": "unbound_receipt", "status": "completed_validated"}
            ],
        },
        load_verified_investigations=lambda *_args, **_kwargs: [],
    )
    result = executor(
        evaluation={
            "next_loop_tasks": [
                {"task_id": "depth_loop_loop_closure", "dimension": "loop_closure"}
            ]
        },
        signal_context={"topic_id": "topic_agent_systems"},
        iteration_result={"state_path": str(state_path)},
        expert_corpus_documents=[],
        source_document_chunks=[],
        idea_signatures=[],
        artifact_dir=tmp_path,
        run_id="golden_agent_systems",
        iteration_id="iteration_01",
    )

    assert result["status"] == "blocked"
    assert result["metadata"]["blocked_reason"] == "loop_investigation_receipts_unverified"
    conn.close()
