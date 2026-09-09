from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from getinfo.intelligence.daily_heavy import _build_expert_lens_improvement_executor
from getinfo.intelligence.expert_lens_depth_loop import _score_source_grounding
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


def test_daily_heavy_improvement_executor_closes_loop_with_new_relevant_source_chunks(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "expert-loop-closure.sqlite"
    init_sqlite(db_path)
    conn = sqlite3.connect(db_path)
    now = "2026-07-30T00:00:00+00:00"
    documents = [
        (
            "doc_flashinfer",
            "https://arxiv.org/abs/2601.00227",
            "FlashInfer-Bench: AI-driven LLM kernel systems",
            "paper_fulltext",
        ),
        (
            "doc_unrelated",
            "https://example.com/restaurant-guide",
            "Restaurant guide",
            "public_web",
        ),
    ]
    conn.executemany(
        """
        INSERT INTO source_documents(
          id, source_url, title, source_type, privacy_scope, extraction_method,
          raw_json, created_at, updated_at
        ) VALUES (?, ?, ?, ?, 'public', 'fixture', '{}', ?, ?)
        """,
        [(*document, now, now) for document in documents],
    )
    conn.executemany(
        """
        INSERT INTO document_chunks(
          id, document_id, chunk_index, block_ids_json, text, char_count,
          content_hash, raw_json, created_at
        ) VALUES (?, ?, 0, '[]', ?, ?, ?, '{}', ?)
        """,
        [
            (
                "chunk_flashinfer_new",
                "doc_flashinfer",
                (
                    "FlashInfer-Bench evaluates CUDA kernel generation agents with an immutable "
                    "correctness verifier, profiler traces, latency baselines, and ablation metrics."
                ),
                139,
                "hash_flashinfer",
                now,
            ),
            (
                "chunk_unrelated",
                "doc_unrelated",
                "A short guide to restaurant reservations and dining rooms.",
                56,
                "hash_unrelated",
                now,
            ),
        ],
    )
    conn.commit()

    executor = _build_expert_lens_improvement_executor(
        conn=conn,
        profiles=[],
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
            "topic_id": "topic_kernel_design_autoresearch",
            "title": "Kernel Design AutoResearch",
            "summary": "FlashInfer CUDA kernel agent profiler benchmark",
            "topics": ["kernel design", "FlashInfer", "CUDA"],
        },
        expert_corpus_documents=[],
        source_document_chunks=[
            {
                "chunk_id": "chunk_existing",
                "document_id": "doc_existing",
                "source_url": "https://example.com/existing",
                "title": "Existing kernel note",
                "text": "Existing evidence.",
            }
        ],
        idea_signatures=[],
        artifact_dir=tmp_path,
        run_id="loop_closure_test",
        iteration_id="iteration_01",
    )

    assert result["status"] == "completed"
    assert result["completed_task_ids"] == ["depth_loop_loop_closure"]
    assert result["new_evidence_ids"] == ["chunk_flashinfer_new"]
    assert result["receipts"][0]["status"] == "validated"
    assert result["receipts"][0]["provider"] == "sqlite_research_corpus"
    returned_chunk_ids = {
        item["chunk_id"] for item in result["source_document_chunks"]
    }
    assert "chunk_existing" in returned_chunk_ids
    assert "chunk_flashinfer_new" in returned_chunk_ids
    assert "chunk_unrelated" not in returned_chunk_ids
    conn.close()


def test_daily_heavy_improvement_executor_fulfills_source_grounding_task(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "expert-source-grounding.sqlite"
    init_sqlite(db_path)
    conn = sqlite3.connect(db_path)
    now = "2026-08-15T00:00:00+00:00"
    for index in range(8):
        document_id = f"doc_grounding_{index}"
        chunk_id = f"chunk_grounding_{index}"
        conn.execute(
            """
            INSERT INTO source_documents(
              id, source_url, title, source_type, privacy_scope, extraction_method,
              raw_json, created_at, updated_at
            ) VALUES (?, ?, ?, 'paper_fulltext', 'public', 'fixture', '{}', ?, ?)
            """,
            (
                document_id,
                f"https://example.com/grounding/{index}",
                f"Grounded AV-AIVAT research evidence {index}",
                now,
                now,
            ),
        )
        text = (
            "AV-AIVAT counterfactual poker evaluation exploitability baseline "
            f"variance estimator evidence {index}."
        )
        conn.execute(
            """
            INSERT INTO document_chunks(
              id, document_id, chunk_index, block_ids_json, text, char_count,
              content_hash, raw_json, created_at
            ) VALUES (?, ?, 0, '[]', ?, ?, ?, '{}', ?)
            """,
            (chunk_id, document_id, text, len(text), f"hash_grounding_{index}", now),
        )
    conn.commit()

    current_chunks = [
        {
            "chunk_id": f"chunk_existing_{index}",
            "document_id": f"doc_existing_{index}",
            "source_url": f"https://example.com/existing/{index}",
            "title": f"Existing AV-AIVAT evidence {index}",
            "text": "Existing counterfactual evaluation evidence.",
        }
        for index in range(11)
    ]
    executor = _build_expert_lens_improvement_executor(conn=conn, profiles=[])
    result = executor(
        evaluation={
            "next_loop_tasks": [
                {
                    "task_id": "depth_loop_source_document_grounding",
                    "dimension": "source_document_grounding",
                }
            ]
        },
        signal_context={
            "topic_id": "topic_av_aivat",
            "title": "AV-AIVAT poker evaluation",
            "summary": "Counterfactual variance reduction exploitability baseline",
            "topics": ["AV-AIVAT", "poker", "evaluation"],
        },
        expert_corpus_documents=[],
        source_document_chunks=current_chunks,
        idea_signatures=[],
        artifact_dir=tmp_path,
        run_id="source_grounding_test",
        iteration_id="iteration_02",
    )

    assert result["status"] == "completed"
    assert result["completed_task_ids"] == [
        "depth_loop_source_document_grounding"
    ]
    assert len(result["new_evidence_ids"]) == 5
    assert len(result["source_document_chunks"]) == 16
    assert result["receipts"][0]["task_id"] == (
        "depth_loop_source_document_grounding"
    )
    score, blockers = _score_source_grounding(
        source_document_chunks=result["source_document_chunks"],
        workflow={},
        analysis_artifact={},
    )
    assert score == 10.0
    assert blockers == []
    conn.close()
