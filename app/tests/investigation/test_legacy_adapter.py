from __future__ import annotations

import base64
import hashlib
import io
import json
import sqlite3
import tarfile
import urllib.error
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from getinfo.intelligence.exploration_loop import (
    _LegacyGovernedInvestigationBackend,
    _LegacyModelDriver,
    _analysis_evidence_pack_items,
    _ai_synthesis,
    _apply_intake_decision,
    _ai_critique,
    _collect_round_results,
    _compile_atomic_nonblocking_child_tasks,
    _direct_source_text,
    _evaluate_atomic_acceptance,
    _expert_result_qualification,
    _expert_contrasting_excerpt,
    _effective_allow_noncritical_gaps,
    _legacy_result_identity,
    _legacy_investigation_contract_id,
    _parse_arxiv_atom,
    _persist_generated_exploration_tasks,
    _render_synthesis_payload_markdown,
    _task_scope_identity,
    _task_seed_results,
    _write_result_artifact,
    hydrate_agent_systems_branch_gaps,
    hydrate_registered_expert_corpus,
    run_exploration_loop,
)
from getinfo.harness.capabilities import ModelRequest
from getinfo.investigation import (
    CanonicalSourceIdentity,
    EvidenceSet,
    InvestigationContract,
    QuestionPlanner,
)
from getinfo.storage.sqlite_capsule import init_sqlite
from getinfo.sources.identity import canonicalize_url
from getinfo.utils import utc_now


def _database(tmp_path: Path) -> sqlite3.Connection:
    path = tmp_path / "legacy-adapter.sqlite"
    init_sqlite(path)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    now = utc_now()
    conn.execute(
        """
        INSERT INTO research_topics (id, title, status, priority, raw_json, created_at, updated_at)
        VALUES ('topic_false_success', 'False Success', 'active', 'p0', '{}', ?, ?)
        """,
        (now, now),
    )
    conn.execute(
        """
        INSERT INTO exploration_tasks
          (id, topic_id, parent_hypothesis_id, task_type, status, priority, privacy_scope,
           query, rationale, task_json, created_at, updated_at)
        VALUES ('task_false_success', 'topic_false_success', NULL,
                'paper_fulltext_backfill', 'queued', 'p0', 'public',
                'Single seeded paper with unavailable research models',
                'Reproduce the July 10 false-success path', ?, ?, ?)
        """,
        (
            json.dumps(
                {
                    "publication": {
                        "title": "Seeded Paper",
                        "canonical_url": "https://arxiv.org/abs/2606.12345",
                        "pdf_url": "https://arxiv.org/pdf/2606.12345",
                        "authors": ["Fixture Author"],
                    }
                },
                sort_keys=True,
            ),
            now,
            now,
        ),
    )
    conn.commit()
    return conn


def _legacy_model_request() -> ModelRequest:
    return ModelRequest(
        request_id="legacy-route-test",
        agent_id="legacy-route-test",
        prompt="Return governed JSON.",
        output_schema={"type": "object"},
    )


def test_legacy_model_driver_maps_reported_identity_to_selected_wrapper_route() -> None:
    driver = _LegacyModelDriver(
        stage="critic",
        callback=lambda: {
            "converged": True,
            "_ai": {
                "status": "pass",
                "provider": "fixture",
                "model": "fixture-high",
            },
        },
        ai_mode="mock",
    )

    response = driver.generate_json(_legacy_model_request())

    assert response.status == "completed"
    assert (response.provider, response.model) == ("legacy_ai", "mock")
    assert (driver.last_provider, driver.last_model) == ("fixture", "fixture-high")


def test_legacy_model_driver_blocks_success_without_reported_identity() -> None:
    driver = _LegacyModelDriver(
        stage="critic",
        callback=lambda: {
            "converged": True,
            "_ai": {"status": "pass", "provider": "fixture"},
        },
        ai_mode="mock",
    )

    response = driver.generate_json(_legacy_model_request())

    assert response.status == "blocked"
    assert (response.provider, response.model) == ("legacy_ai", "mock")
    assert response.error_type == "missing_ai_identity"


def test_atomic_acceptance_requires_every_named_document_with_readable_body() -> None:
    task = {
        "id": "task_atomic_docs",
        "topic_id": "topic_false_success",
        "task_type": "source_document_reread",
        "query": "Read the three KDA workflow documents",
        "task_json": json.dumps(
            {
                "contract_version": "atomic_exploration_v1",
                "atomic_acceptance": {
                    "required_target_tokens": [
                        "docs/agent-flow.md",
                        "prompts/basic-flow.md",
                        "CLAUDE.md",
                    ],
                    "minimum_target_matches": 3,
                    "minimum_document_chars": 120,
                    "minimum_distinct_urls": 3,
                },
            }
        ),
    }
    evidence = [
        {
            "provider": "direct_source_fetch",
            "source_type": "source_document",
            "title": path,
            "url": f"https://raw.githubusercontent.com/mit-han-lab/kernel-design-agents/main/{path}",
            "summary": body,
            "raw": {"body": body},
        }
        for path, body in (
            ("docs/agent-flow.md", "A" * 400),
            ("prompts/basic-flow.md", "B" * 400),
            ("CLAUDE.md", "C" * 400),
        )
    ]

    complete = _evaluate_atomic_acceptance(task, evidence)
    incomplete = _evaluate_atomic_acceptance(task, evidence[:-1])

    assert complete["applicable"] is True
    assert complete["satisfied"] is True
    assert complete["blocking_gaps"] == []
    assert complete["matched_targets"] == [
        "docs/agent-flow.md",
        "prompts/basic-flow.md",
        "CLAUDE.md",
    ]
    assert incomplete["satisfied"] is False
    assert "missing_atomic_target:claude.md" in incomplete["blocking_gaps"]
    assert "atomic_target_count:2/3" in incomplete["blocking_gaps"]


def test_atomic_runtime_policy_migrates_historical_noncritical_gap_setting() -> None:
    assert _effective_allow_noncritical_gaps(
        {
            "contract_version": "atomic_exploration_v1",
            "allow_noncritical_gaps": False,
            "origin_run_id": "historical-run",
        }
    ) is True
    assert _effective_allow_noncritical_gaps(
        {"contract_version": "atomic_exploration_v1"}
    ) is True
    assert _effective_allow_noncritical_gaps(
        {"contract_version": "legacy", "allow_noncritical_gaps": False}
    ) is False
    assert _effective_allow_noncritical_gaps(
        {"contract_version": "legacy", "allow_noncritical_gaps": True}
    ) is True


def test_analysis_evidence_pack_surfaces_immutable_document_provenance() -> None:
    body = "first line\nsecond line\nthird line"

    packed = _analysis_evidence_pack_items(
        [
            {
                "provider": "direct_source_fetch",
                "title": "agent-flow.md",
                "url": "https://github.com/org/repo/blob/main/docs/agent-flow.md",
                "summary": body,
                "source_type": "source_document",
                "raw": {
                    "body": body,
                    "repository": "org/repo",
                    "path": "docs/agent-flow.md",
                    "immutable_source_url": (
                        "https://api.github.com/repos/org/repo/git/blobs/blob123"
                    ),
                    "git_blob_sha": "blob123",
                    "source_bytes_sha256": "content123",
                    "captured_at": "2026-07-22T11:00:00+00:00",
                },
            }
        ]
    )

    assert packed[0]["immutable_provenance"] == {
        "repository": "org/repo",
        "path": "docs/agent-flow.md",
        "immutable_source_url": (
            "https://api.github.com/repos/org/repo/git/blobs/blob123"
        ),
        "git_blob_sha": "blob123",
        "source_bytes_sha256": "content123",
        "captured_at": "2026-07-22T11:00:00+00:00",
        "line_count": 3,
    }


def test_pre_synthesis_task_progress_is_not_a_source_contradiction() -> None:
    identity = CanonicalSourceIdentity(
        source_id="source_agent_flow",
        canonical_url="https://github.com/org/repo/blob/main/docs/agent-flow.md",
        document_id="doc_agent_flow",
        publisher_host="github.com",
        source_family="github_source_document",
        independence_group="repo:github:org/repo",
        provenance_kind="source_document",
        privacy_scope="public",
        capture_ids=("capture_agent_flow",),
        evidence_ids=("ev_agent_flow",),
    )
    evidence = EvidenceSet(
        sources=(identity,),
        claims=(),
        contradictions=(),
        critical_gaps=(),
        blackboard_anchor="test",
        context_anchor="context",
    )

    contradictions, gaps = (
        _LegacyGovernedInvestigationBackend._contradictions_from_payload(
            {
                "contradictions": [
                    {
                        "contradiction_scope": "task_progress",
                        "claim": "The deterministic gate says evidence is sufficient.",
                        "counterpoint": "The final ledger has not been rendered yet.",
                        "severity": "high",
                        "evidence_urls": [identity.canonical_url],
                    },
                    {
                        "claim": (
                            "The deterministic critique marks the task converged and "
                            "atomic acceptance satisfied."
                        ),
                        "counterpoint": (
                            "That does not yet satisfy product-level criteria requiring "
                            "the final page-cited ledger."
                        ),
                        "severity": "high",
                        "evidence_urls": [identity.canonical_url],
                    },
                    {
                        "claim": (
                            "The deterministic critique reports that the task has "
                            "converged and atomic acceptance is satisfied."
                        ),
                        "counterpoint": (
                            "Those checks do not establish the substantive success "
                            "criteria for complete section coverage."
                        ),
                        "severity": "high",
                        "evidence_urls": [identity.canonical_url],
                    }
                ]
            },
            evidence,
        )
    )

    assert contradictions == ()
    assert gaps == ()


def test_task_progress_contradiction_does_not_prevent_critic_convergence(
    tmp_path: Path,
    monkeypatch,
) -> None:
    def fake_agent(**_kwargs):
        return {
            "gaps": [],
            "follow_up_queries": [],
            "contradictions": [
                {
                    "contradiction_scope": "task_progress",
                    "claim": "The deterministic critique marks the evidence converged.",
                    "counterpoint": "The final evidence ledger has not been rendered yet.",
                    "severity": "high",
                    "resolved": False,
                }
            ],
            "converged": True,
            "reason": "The collected source evidence is sufficient for synthesis.",
            "risk_flags": [],
            "_ai": {"status": "pass"},
        }

    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.run_ai_json_agent",
        fake_agent,
    )
    result = _ai_critique(
        task={
            "id": "task_progress_only",
            "topic_id": "topic_kda",
            "task_type": "source_document_reread",
            "query": "Read one governed source document.",
            "privacy_scope": "public",
            "task_json": "{}",
        },
        evidence=[],
        deterministic={
            "gaps": [],
            "follow_up_queries": [],
            "converged": True,
        },
        budget={"max_follow_up_queries": 2},
        artifact_dir=tmp_path,
        run_id="critic_task_progress_convergence",
        ai_mode="dynamic",
    )

    assert result["contradictions"] == []
    assert result["follow_up_queries"] == []
    assert result["converged"] is True


def test_atomic_synthesis_contract_requires_a_locator_bound_evidence_product(
    tmp_path: Path,
    monkeypatch,
) -> None:
    captured: dict[str, object] = {}

    def fake_agent(**kwargs):
        captured.update(kwargs)
        return {
            "title": "Agent workflow specification",
            "summary": "Grounded synthesis.",
            "evidence_product": {
                "product_type": "ordered_workflow_specification",
                "coverage_status": "complete",
                "sections": [],
                "unresolved_requirements": [],
            },
            "hypotheses": [],
            "contradictions": [],
            "next_exploration_tasks": [],
            "confidence": 0.8,
            "_ai": {"status": "pass"},
        }

    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.run_ai_json_agent",
        fake_agent,
    )
    task = {
        "id": "task_atomic_synthesis_product",
        "topic_id": "topic_kda",
        "task_type": "source_document_reread",
        "query": "Return one ordered workflow specification.",
        "rationale": "Recover the documented workflow.",
        "privacy_scope": "public",
        "task_json": json.dumps(
            {
                "contract_version": "atomic_exploration_v1",
                "success_criteria": [
                    "Return every documented phase with immutable source locators."
                ],
                "non_goals": ["Do not infer undocumented behavior."],
            }
        ),
    }

    _ai_synthesis(
        task=task,
        evidence=[
            {
                "provider": "direct_source_fetch",
                "title": "agent-flow.md",
                "url": "https://github.com/org/repo/blob/main/docs/agent-flow.md",
                "summary": "Research, implement, verify.",
                "source_type": "source_document",
                "raw": {
                    "body": "Research\nImplement\nVerify",
                    "immutable_source_url": (
                        "https://api.github.com/repos/org/repo/git/blobs/blob123"
                    ),
                    "git_blob_sha": "blob123",
                },
            }
        ],
        critiques=[],
        artifact_dir=tmp_path,
        run_id="atomic_synthesis_product",
        ai_mode="dynamic",
    )

    output_contract = captured["output_contract"]
    assert "evidence_product" in output_contract
    assert output_contract["evidence_product"]["sections"][0]["findings"][0][
        "source_locator"
    ]
    assert "requested evidence product" in str(captured["task"]).lower()


def test_evidence_product_findings_become_grounded_final_claims() -> None:
    identity = CanonicalSourceIdentity(
        source_id="source_agent_flow",
        canonical_url="https://github.com/org/repo/blob/main/docs/agent-flow.md",
        document_id="doc_agent_flow",
        publisher_host="github.com",
        source_family="github_source_document",
        independence_group="repo:github:org/repo",
        provenance_kind="source_document",
        privacy_scope="public",
        capture_ids=("capture_agent_flow",),
        evidence_ids=("ev_agent_flow",),
    )
    evidence = EvidenceSet(
        sources=(identity,),
        claims=(),
        contradictions=(),
        critical_gaps=(),
        blackboard_anchor="test",
        context_anchor="context",
    )

    claims = _LegacyGovernedInvestigationBackend._claims_from_synthesis(
        {
            "evidence_product": {
                "product_type": "workflow_specification",
                "coverage_status": "complete",
                "sections": [
                    {
                        "heading": "Verify",
                        "findings": [
                            {
                                "claim": "The verifier checks the declared workload set.",
                                "claim_type": "fact",
                                "source_url": identity.canonical_url,
                                "source_locator": "blob123:L20-L28",
                            }
                        ],
                    }
                ],
                "unresolved_requirements": [],
            },
            "hypotheses": [],
        },
        evidence,
    )

    assert len(claims) == 1
    assert claims[0].claim_type == "fact"
    assert claims[0].supporting_evidence_ids == ("ev_agent_flow",)


def test_synthesis_evidence_product_renders_as_groundable_markdown() -> None:
    text = _render_synthesis_payload_markdown(
        {
            "title": "Agent workflow specification",
            "summary": "The workflow separates implementation and verification.",
            "evidence_product": {
                "product_type": "workflow_specification",
                "coverage_status": "complete",
                "sections": [
                    {
                        "heading": "Verifier",
                        "findings": [
                            {
                                "claim": "The verifier checks every declared workload.",
                                "claim_type": "fact",
                                "source_url": "https://github.com/org/repo/blob/main/docs/agent-flow.md",
                                "source_locator": "blob123:L20-L28",
                            }
                        ],
                    }
                ],
                "unresolved_requirements": [],
            },
        }
    )

    assert text.startswith("# Agent workflow specification")
    assert "## Evidence Product" in text
    assert "### Verifier" in text
    assert "blob123:L20-L28" in text
    assert "https://github.com/org/repo/blob/main/docs/agent-flow.md" in text


def test_expert_contrast_excerpt_recognizes_explicit_method_limitation() -> None:
    text = (
        "Language models are still confined to token-level left-to-right decisions. "
        "They can fall short on tasks requiring strategic lookahead. "
        "The proposed method improves Game of 24 accuracy."
    )

    excerpt = _expert_contrasting_excerpt(text)

    assert "confined to" in excerpt
    assert "fall short" in excerpt
    assert "improves Game of 24" not in excerpt


def test_exploration_critic_receives_explicit_bootstrap_contract(
    tmp_path: Path,
    monkeypatch,
) -> None:
    captured: dict[str, object] = {}

    def fake_agent(**kwargs):
        captured.update(kwargs)
        return {
            "gaps": [],
            "follow_up_queries": [],
            "contradictions": [],
            "converged": True,
            "reason": "Bootstrap acceptance is satisfied.",
            "risk_flags": [],
            "_ai": {"status": "pass"},
        }

    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.run_ai_json_agent",
        fake_agent,
    )
    task = {
        "id": "task_expert_bootstrap",
        "topic_id": "topic_expert",
        "task_type": "expert_corpus_backfill",
        "query": "bootstrap item-level operator corpus",
        "rationale": "Hydrate enough method evidence for the production audit.",
        "privacy_scope": "public",
        "task_json": json.dumps(
            {
                "bootstrap_acceptance": {
                    "method_documents_min": 3,
                    "method_source_types_min": 2,
                },
                "success_criteria": ["hydrate registered item-level primary works"],
                "non_goals": ["Do not require a complete biography in this task."],
                "allow_noncritical_gaps": True,
            }
        ),
    }

    _ai_critique(
        task=task,
        evidence=[],
        deterministic={
            "gaps": [],
            "follow_up_queries": [],
            "converged": True,
        },
        budget={"max_follow_up_queries": 2},
        artifact_dir=tmp_path,
        run_id="critic_bootstrap_contract",
        ai_mode="dynamic",
    )

    task_contract = captured["evidence_pack"]["task_contract"]
    assert task_contract["bootstrap_acceptance"]["method_documents_min"] == 3
    assert task_contract["allow_noncritical_gaps"] is True
    assert "complete biography" in task_contract["non_goals"][0].lower()


def test_exploration_critic_compiles_document_links_for_unresolved_gaps(
    tmp_path: Path,
    monkeypatch,
) -> None:
    def fake_agent(**_kwargs):
        return {
            "gaps": [
                "The Definition and Workload pages were not retrieved, so the field-level schema is missing."
            ],
            "follow_up_queries": [],
            "contradictions": [],
            "converged": False,
            "reason": "The documentation index identifies exact missing evidence.",
            "risk_flags": ["missing_primary_document"],
            "_ai": {"status": "pass"},
        }

    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.run_ai_json_agent",
        fake_agent,
    )
    task = {
        "id": "task_gap_action_compiler",
        "topic_id": "topic_flashinfer_bench",
        "task_type": "source_document_reread",
        "query": "Read the FlashInfer-Bench schema and workload methodology.",
        "privacy_scope": "public",
        "task_json": "{}",
    }
    evidence = [
        {
            "provider": "direct_source_fetch",
            "title": "FlashInfer-Bench documentation index",
            "url": "https://bench.flashinfer.ai/docs/llms.txt",
            "summary": "Documentation index",
            "source_type": "source_document",
            "raw": {
                "body": (
                    "- [Definition](https://bench.flashinfer.ai/docs/flashinfer-trace/definition.md)\n"
                    "- [Workload](https://bench.flashinfer.ai/docs/flashinfer-trace/workload.md)\n"
                    "- [FlashInfer Trace Schema](https://bench.flashinfer.ai/docs/flashinfer-trace/index.md)\n"
                    "- [Installation](https://bench.flashinfer.ai/docs/start/installation.md)"
                )
            },
        }
    ]

    result = _ai_critique(
        task=task,
        evidence=evidence,
        deterministic={"gaps": [], "follow_up_queries": [], "converged": True},
        budget={"max_follow_up_queries": 2},
        artifact_dir=tmp_path,
        run_id="critic_gap_action_compiler",
        ai_mode="dynamic",
    )

    assert result["converged"] is False
    assert len(result["follow_up_queries"]) == 2
    assert any("definition.md" in query for query in result["follow_up_queries"])
    assert any("workload.md" in query for query in result["follow_up_queries"])
    assert all("installation.md" not in query for query in result["follow_up_queries"])


def test_atomic_critic_keeps_adjacent_research_gaps_nonblocking(
    tmp_path: Path,
    monkeypatch,
) -> None:
    captured: dict[str, object] = {}

    def fake_agent(**kwargs):
        captured.update(kwargs)
        return {
            "gaps": ["Repository commit history and downstream production adoption are unknown."],
            "blocking_acceptance_gaps": [
                "Repository commit history and downstream production adoption are unknown."
            ],
            "follow_up_nonblocking_gaps": [
                "Repository commit history",
                "Downstream production adoption",
            ],
            "follow_up_queries": [],
            "contradictions": [],
            "converged": False,
            "reason": "The declared documents are complete; adjacent questions need child tasks.",
            "risk_flags": [],
            "_ai": {"status": "pass"},
        }

    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.run_ai_json_agent",
        fake_agent,
    )
    atomic_acceptance = {
        "applicable": True,
        "satisfied": True,
        "blocking_gaps": [],
        "matched_targets": ["docs/agent-flow.md"],
        "missing_targets": [],
        "minimum_distinct_urls": 1,
    }
    task = {
        "id": "task_atomic_critic",
        "topic_id": "topic_kda",
        "task_type": "source_document_reread",
        "query": "docs/agent-flow.md",
        "rationale": "Read the declared workflow document.",
        "privacy_scope": "public",
        "task_json": json.dumps(
            {
                "contract_version": "atomic_exploration_v1",
                "evidence_targets": ["docs/agent-flow.md"],
                "success_criteria": ["Capture the declared document."],
                "non_goals": ["Repository history and downstream adoption."],
                "atomic_acceptance": {
                    "required_target_tokens": ["docs/agent-flow.md"],
                    "minimum_target_matches": 1,
                    "minimum_document_chars": 120,
                    "minimum_distinct_urls": 1,
                },
            }
        ),
    }

    result = _ai_critique(
        task=task,
        evidence=[],
        deterministic={
            "gaps": [],
            "follow_up_queries": [],
            "converged": True,
            "atomic_acceptance": atomic_acceptance,
        },
        budget={"max_follow_up_queries": 2},
        artifact_dir=tmp_path,
        run_id="atomic_critic_nonblocking",
        ai_mode="dynamic",
    )

    assert result["gaps"] == []
    assert result["converged"] is True
    assert result["follow_up_nonblocking_gaps"] == [
        "Repository commit history",
        "Downstream production adoption",
    ]
    task_contract = captured["evidence_pack"]["task_contract"]
    assert task_contract["contract_version"] == "atomic_exploration_v1"
    assert task_contract["evidence_targets"] == ["docs/agent-flow.md"]
    assert task_contract["atomic_acceptance"]["minimum_target_matches"] == 1


def test_atomic_acceptance_rejects_long_search_snippet_as_document_body() -> None:
    task = {
        "id": "task_search_snippet_false_completion",
        "task_json": json.dumps(
            {
                "contract_version": "atomic_exploration_v1",
                "atomic_acceptance": {
                    "required_target_tokens": ["docs/agent-flow.md"],
                    "minimum_target_matches": 1,
                    "minimum_document_chars": 120,
                    "minimum_distinct_urls": 1,
                },
            }
        ),
    }
    evidence = [
        {
            "provider": "brave_web",
            "source_type": "web_search",
            "title": "docs/agent-flow.md search result",
            "url": "https://github.com/example/repo/blob/main/docs/agent-flow.md",
            "summary": "This is only a search result excerpt. " * 20,
            "raw": {"query": "docs/agent-flow.md", "discovery_only": True},
        }
    ]

    result = _evaluate_atomic_acceptance(task, evidence)

    assert result["satisfied"] is False
    assert result["readable_document_count"] == 0
    assert "missing_atomic_target:docs/agent-flow.md" in result["blocking_gaps"]


def test_atomic_acceptance_reads_typed_legacy_document_chunks() -> None:
    task = {
        "id": "task_typed_document_chunk",
        "task_json": json.dumps(
            {
                "contract_version": "atomic_exploration_v1",
                "atomic_acceptance": {
                    "required_target_tokens": [],
                    "minimum_target_matches": 0,
                    "minimum_document_chars": 120,
                    "minimum_distinct_urls": 1,
                },
            }
        ),
    }
    document_text = (
        "A grounded source-document chunk explains the mechanism, experiment, "
        "baseline, evaluation protocol, and falsification conditions in enough "
        "detail to support a bounded research synthesis. "
    ) * 2
    evidence = [
        {
            "canonical_url": "https://example.com/research/full-document",
            "document_id": "doc_grounded_1",
            "raw": {
                "legacy_result": {
                    "provider": "dossier_topic_chunks",
                    "source_type": "research_page",
                    "title": "Grounded research document",
                    "url": "https://example.com/research/full-document",
                    "summary": document_text,
                    "raw": {
                        "document_id": "doc_grounded_1",
                        "chunk_id": "chunk_grounded_1",
                    },
                }
            },
        }
    ]

    result = _evaluate_atomic_acceptance(task, evidence)

    assert result["satisfied"] is True
    assert result["readable_document_count"] == 1
    assert result["distinct_url_count"] == 1


def test_exact_routes_read_declared_targets_when_query_is_generic(
    tmp_path: Path,
    monkeypatch,
) -> None:
    task = {
        "id": "task_declared_exact_targets",
        "task_type": "benchmark_methodology_audit",
        "topic_id": "topic_flashinfer_bench",
        "query": "Produce one bounded evidence ledger.",
        "privacy_scope": "public",
        "task_json": json.dumps(
            {
                "contract_version": "atomic_exploration_v1",
                "evidence_targets": [
                    "https://github.com/example/kernel-agent",
                    "Repository path docs/agent-flow.md",
                    "https://arxiv.org/pdf/2501.01005v2",
                    "https://bench.flashinfer.ai/docs/flashinfer-trace/definition.md",
                ],
            }
        ),
    }
    fetched_web: list[str] = []
    fetched_arxiv: list[tuple[str, str]] = []

    def fake_github_fetch(url: str, *, headers: dict[str, str], timeout: float):
        body = "# Agent Flow\n" + "bounded workflow evidence\n" * 20
        return {
            "path": "docs/agent-flow.md",
            "html_url": "https://github.com/example/kernel-agent/blob/main/docs/agent-flow.md",
            "content": base64.b64encode(body.encode("utf-8")).decode("ascii"),
            "encoding": "base64",
        }

    def fake_fulltext(method: str, url: str):
        fetched_arxiv.append((method, url))
        return ("Abstract\nMethod\nExperiments\n" * 100, {"extractor": "fixture"})

    def fake_fetch(url: str, *, timeout: float = 20.0, headers=None) -> str:
        fetched_web.append(url)
        return "# Definition\n" + "schema field constraint\n" * 20

    monkeypatch.setattr("getinfo.intelligence.exploration_loop._github_fetch_json", fake_github_fetch)
    monkeypatch.setattr("getinfo.intelligence.document_grounding._fetch_publication_text", fake_fulltext)
    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.fetch_public_url_text",
        fake_fetch,
    )
    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.PROVIDERS",
        {
            name: (lambda query, *, max_results=5: [])
            for name in (
                "brave_web",
                "bing_rss",
                "hn_algolia",
                "github_repos",
                "arxiv_api",
                "openalex",
            )
        },
    )
    db_path = init_sqlite(tmp_path / "declared-exact-targets.sqlite")
    with sqlite3.connect(db_path) as conn:
        results, attempts = _collect_round_results(
            task["query"],
            task=task,
            conn=conn,
            max_results_per_provider=2,
        )

    direct = [item for item in results if item["provider"] == "direct_source_fetch"]
    assert {item["source_type"] for item in direct} == {"source_document", "paper_fulltext"}
    assert any(item.get("raw", {}).get("path") == "docs/agent-flow.md" for item in direct)
    assert any(item.get("raw", {}).get("arxiv_id") == "2501.01005v2" for item in direct)
    assert any(item["url"].endswith("definition.md") for item in direct)
    assert fetched_arxiv == [
        ("arxiv_html_fulltext", "https://arxiv.org/html/2501.01005v2")
    ]
    assert fetched_web == ["https://bench.flashinfer.ai/docs/flashinfer-trace/definition.md"]
    assert not [attempt for attempt in attempts if attempt.get("status") == "error"]


def test_exact_github_pdf_target_is_extracted_with_page_boundaries(
    tmp_path: Path,
    monkeypatch,
) -> None:
    task = {
        "id": "task_exact_github_pdf",
        "task_type": "source_document_reread",
        "topic_id": "topic_kernel_design_autoresearch",
        "query": "Produce one page-anchored technical report ledger.",
        "privacy_scope": "public",
        "task_json": json.dumps(
            {
                "contract_version": "atomic_exploration_v1",
                "evidence_targets": [
                    "https://github.com/mit-han-lab/mlsys2026-flashinfer-contest",
                    "docs/HAN_Lab_Kernel_Mafia_Technical_Report.pdf",
                ],
            }
        ),
    }
    pdf_bytes = b"%PDF-fixture-binary"
    extracted = (
        "[Page 1]\nTechnical report workflow, measurements, and limitations.\n\n"
        "[Page 2]\nAgent roles, tools, baselines, and evaluation evidence.\n"
    ) * 3

    def fake_github_fetch(url: str, *, headers: dict[str, str], timeout: float):
        return {
            "path": "docs/HAN_Lab_Kernel_Mafia_Technical_Report.pdf",
            "html_url": (
                "https://github.com/mit-han-lab/mlsys2026-flashinfer-contest/"
                "blob/main/docs/HAN_Lab_Kernel_Mafia_Technical_Report.pdf"
            ),
            "content": base64.b64encode(pdf_bytes).decode("ascii"),
            "encoding": "base64",
            "sha": "f" * 40,
        }

    extracted_inputs: list[bytes] = []

    def fake_extract(data: bytes, *, max_pages: int = 80) -> str:
        extracted_inputs.append(data)
        return extracted

    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop._github_fetch_json",
        fake_github_fetch,
    )
    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop._extract_pdf_document",
        fake_extract,
        raising=False,
    )
    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.PROVIDERS",
        {
            name: (lambda query, *, max_results=5: [])
            for name in (
                "brave_web",
                "bing_rss",
                "hn_algolia",
                "github_repos",
                "arxiv_api",
                "openalex",
            )
        },
    )
    db_path = init_sqlite(tmp_path / "exact-github-pdf.sqlite")
    with sqlite3.connect(db_path) as conn:
        results, attempts = _collect_round_results(
            task["query"],
            task=task,
            conn=conn,
            max_results_per_provider=1,
        )

    pdf_results = [
        item
        for item in results
        if item.get("raw", {}).get("path")
        == "docs/HAN_Lab_Kernel_Mafia_Technical_Report.pdf"
    ]
    assert extracted_inputs == [pdf_bytes]
    assert len(pdf_results) == 1
    assert pdf_results[0]["source_type"] == "source_document"
    assert "[Page 1]" in pdf_results[0]["raw"]["body"]
    assert pdf_results[0]["raw"]["content_type"] == "application/pdf"
    assert any(
        attempt.get("route") == "github_exact_pdf_document"
        and attempt.get("status") == "pass"
        for attempt in attempts
    )


def test_repository_history_task_collects_commit_diffs_for_declared_paths(
    tmp_path: Path,
    monkeypatch,
) -> None:
    task = {
        "id": "task_repository_history",
        "task_type": "repository_history",
        "topic_id": "topic_kernel_design_autoresearch",
        "query": "Produce one commit chronology for the declared KDA paths.",
        "privacy_scope": "public",
        "task_json": json.dumps(
            {
                "evidence_targets": [
                    "https://github.com/mit-han-lab/kernel-design-agents",
                    "Repository paths docs/agent-flow.md and prompts/basic-flow.md",
                ],
            }
        ),
    }

    def fake_github_fetch(url: str, *, headers: dict[str, str], timeout: float):
        if "/commits?" in url and "docs/agent-flow.md" in url:
            return [
                {
                    "sha": "a" * 40,
                    "html_url": "https://github.com/example/commit/aaa",
                    "commit": {
                        "message": "Add agent flow",
                        "author": {"date": "2026-06-01T00:00:00Z", "name": "A"},
                    },
                }
            ]
        if "/commits?" in url and "prompts/basic-flow.md" in url:
            return [
                {
                    "sha": "b" * 40,
                    "html_url": "https://github.com/example/commit/bbb",
                    "commit": {
                        "message": "Refine prompt",
                        "author": {"date": "2026-06-02T00:00:00Z", "name": "B"},
                    },
                }
            ]
        if url.endswith("/commits/" + "a" * 40):
            return {
                "sha": "a" * 40,
                "files": [
                    {
                        "filename": "docs/agent-flow.md",
                        "status": "added",
                        "patch": "@@ -0,0 +1,2 @@\n+# Agent flow\n+Verify evidence",
                    }
                ],
            }
        if url.endswith("/commits/" + "b" * 40):
            return {
                "sha": "b" * 40,
                "files": [
                    {
                        "filename": "prompts/basic-flow.md",
                        "status": "modified",
                        "patch": "@@ -1 +1 @@\n-Plan\n+Plan and verify",
                    }
                ],
            }
        raise AssertionError(url)

    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop._github_fetch_json",
        fake_github_fetch,
    )
    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.PROVIDERS",
        {},
    )
    db_path = init_sqlite(tmp_path / "repository-history.sqlite")
    with sqlite3.connect(db_path) as conn:
        results, attempts = _collect_round_results(
            task["query"],
            task=task,
            conn=conn,
            max_results_per_provider=1,
        )

    history = [item for item in results if item["source_type"] == "repository_history"]
    assert len(history) == 1
    body = history[0]["raw"]["body"]
    assert "docs/agent-flow.md" in body
    assert "prompts/basic-flow.md" in body
    assert "Verify evidence" in body
    assert "Plan and verify" in body
    assert history[0]["raw"]["commit_count"] == 2
    assert any(item.get("route") == "github_repository_history" for item in attempts)


def test_repository_history_task_does_not_pass_with_zero_commits(
    tmp_path: Path,
    monkeypatch,
) -> None:
    task = {
        "id": "task_empty_repository_history",
        "task_type": "repository_history",
        "topic_id": "topic_kernel_design_autoresearch",
        "query": "Produce one commit chronology for the declared KDA paths.",
        "privacy_scope": "public",
        "task_json": json.dumps(
            {
                "evidence_targets": [
                    "https://github.com/Meta-PyTorch/KernelAgent",
                    "Repository paths docs/agent-flow.md and prompts/basic-flow.md",
                ],
            }
        ),
    }

    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop._github_fetch_json",
        lambda *_args, **_kwargs: [],
    )
    monkeypatch.setattr("getinfo.intelligence.exploration_loop.PROVIDERS", {})
    db_path = init_sqlite(tmp_path / "empty-repository-history.sqlite")
    with sqlite3.connect(db_path) as conn:
        results, attempts = _collect_round_results(
            task["query"],
            task=task,
            conn=conn,
            max_results_per_provider=1,
        )

    assert not [item for item in results if item["source_type"] == "repository_history"]
    empty = [item for item in attempts if item.get("route") == "github_repository_history"]
    assert len(empty) == 1
    assert empty[0]["status"] == "missing"
    assert empty[0]["commit_count"] == 0
    assert empty[0]["error"] == "no_commits_for_declared_paths"


def test_issue_tracker_task_collects_open_issues_and_excludes_pull_requests(
    tmp_path: Path,
    monkeypatch,
) -> None:
    task = {
        "id": "task_issue_tracker",
        "task_type": "issue_tracker_search",
        "topic_id": "topic_kernel_design_autoresearch",
        "query": "Produce one open-issue ledger.",
        "privacy_scope": "public",
        "task_json": json.dumps(
            {"evidence_targets": ["https://github.com/mit-han-lab/kernel-design-agents"]}
        ),
    }

    def fake_github_fetch(url: str, *, headers: dict[str, str], timeout: float):
        if url.endswith("/repos/mit-han-lab/kernel-design-agents"):
            return {
                "html_url": "https://github.com/mit-han-lab/kernel-design-agents",
                "has_issues": True,
                "open_issues_count": 2,
            }
        if "/issues?" in url:
            return [
                {
                    "number": 7,
                    "title": "Verifier misses a baseline mismatch",
                    "body": "The verifier accepts a changed baseline.",
                    "state": "open",
                    "created_at": "2026-06-03T00:00:00Z",
                    "closed_at": None,
                    "html_url": "https://github.com/example/issues/7",
                    "user": {"login": "researcher", "html_url": "https://github.com/researcher"},
                    "labels": [{"name": "bug"}],
                },
                {
                    "number": 8,
                    "title": "A pull request",
                    "state": "open",
                    "pull_request": {"url": "https://api.github.com/pulls/8"},
                },
            ]
        raise AssertionError(url)

    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop._github_fetch_json",
        fake_github_fetch,
    )
    monkeypatch.setattr("getinfo.intelligence.exploration_loop.PROVIDERS", {})
    db_path = init_sqlite(tmp_path / "issue-tracker.sqlite")
    with sqlite3.connect(db_path) as conn:
        results, attempts = _collect_round_results(
            task["query"],
            task=task,
            conn=conn,
            max_results_per_provider=1,
        )

    ledgers = [item for item in results if item["source_type"] == "issue_tracker"]
    assert len(ledgers) == 1
    assert ledgers[0]["raw"]["issue_count"] == 1
    assert ledgers[0]["raw"]["issues"][0]["author_login"] == "researcher"
    assert "baseline mismatch" in ledgers[0]["raw"]["body"]
    assert "A pull request" not in ledgers[0]["raw"]["body"]
    assert any(item.get("route") == "github_issue_tracker" for item in attempts)


def test_declared_github_repositories_are_hydrated_without_search_query_urls(
    tmp_path: Path,
    monkeypatch,
) -> None:
    repositories = (
        "https://github.com/mit-han-lab/kernel-design-agents",
        "https://github.com/mit-han-lab/KernelWiki",
    )
    task = {
        "id": "task_lab_continuity",
        "task_type": "lab_strategy_backfill",
        "topic_id": "topic_kernel_design_autoresearch",
        "query": "Produce one artifact-continuity matrix.",
        "privacy_scope": "public",
        "task_json": json.dumps({"evidence_targets": list(repositories)}),
    }

    def fake_github_fetch(url: str, *, headers: dict[str, str], timeout: float):
        repo = "KernelWiki" if "KernelWiki" in url else "kernel-design-agents"
        if url.endswith("/readme"):
            body = f"# {repo}\n" + "primary repository evidence\n" * 20
            return {
                "content": base64.b64encode(body.encode()).decode(),
                "encoding": "base64",
                "html_url": f"https://github.com/mit-han-lab/{repo}/blob/main/README.md",
            }
        return {
            "full_name": f"mit-han-lab/{repo}",
            "html_url": f"https://github.com/mit-han-lab/{repo}",
            "default_branch": "main",
            "description": "Primary lab artifact",
            "updated_at": "2026-07-01T00:00:00Z",
            "archived": False,
        }

    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop._github_fetch_json",
        fake_github_fetch,
    )
    monkeypatch.setattr("getinfo.intelligence.exploration_loop.PROVIDERS", {})
    db_path = init_sqlite(tmp_path / "declared-repositories.sqlite")
    with sqlite3.connect(db_path) as conn:
        results, attempts = _collect_round_results(
            task["query"],
            task=task,
            conn=conn,
            max_results_per_provider=1,
        )

    repo_results = [item for item in results if item["source_type"] == "github_repo"]
    assert {item["url"] for item in repo_results} == set(repositories)
    assert all("primary repository evidence" in item["raw"]["body"] for item in repo_results)
    assert all(item["provider"] == "direct_source_fetch" for item in repo_results)
    assert len(
        [item for item in attempts if item.get("route") == "github_declared_repository"]
    ) == 2


def test_deployment_audit_hydrates_pinned_relevant_repository_files(
    tmp_path: Path,
    monkeypatch,
) -> None:
    repository = "https://github.com/flashinfer-ai/flashinfer-bench"
    task = {
        "id": "task_deployment_evidence",
        "task_type": "deployment_evidence_audit",
        "topic_id": "topic_flashinfer_bench",
        "query": "Map apply deployment into SGLang and vLLM integration points.",
        "privacy_scope": "public",
        "task_json": json.dumps({"evidence_targets": [repository]}),
    }
    revision = "c" * 40

    def fake_github_fetch(url: str, *, headers: dict[str, str], timeout: float):
        if url.endswith("/readme"):
            body = "# FlashInfer-Bench\nDeployment and benchmark framework."
            return {
                "content": base64.b64encode(body.encode()).decode(),
                "encoding": "base64",
            }
        if url.endswith("/commits/main"):
            return {"sha": revision}
        if "/git/trees/" in url:
            return {
                "sha": "tree-sha",
                "truncated": False,
                "tree": [
                    {"type": "blob", "path": "src/flashinfer_bench/apply.py", "size": 4000},
                    {"type": "blob", "path": "src/flashinfer_bench/integrations/sglang.py", "size": 3000},
                    {"type": "blob", "path": "src/flashinfer_bench/integrations/vllm.py", "size": 3000},
                    {"type": "blob", "path": "assets/logo.png", "size": 2000},
                ],
            }
        return {
            "full_name": "flashinfer-ai/flashinfer-bench",
            "html_url": repository,
            "default_branch": "main",
            "description": "Benchmark and deployment framework",
        }

    fetched_raw: list[str] = []

    def fake_fetch_text(
        url: str,
        *,
        timeout: float = 20.0,
        headers=None,
        max_bytes: int = 0,
    ) -> bytes:
        fetched_raw.append(url)
        path = urllib.parse.unquote(url.rsplit("/", 1)[-1])
        return f"# source for {path}\ndef apply():\n    return 'integration'\n".encode()

    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop._github_fetch_json",
        fake_github_fetch,
    )
    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.fetch_public_url_bytes",
        fake_fetch_text,
    )
    monkeypatch.setattr("getinfo.intelligence.exploration_loop.PROVIDERS", {})
    db_path = init_sqlite(tmp_path / "deployment-repository-snapshot.sqlite")
    with sqlite3.connect(db_path) as conn:
        results, attempts = _collect_round_results(
            task["query"],
            task=task,
            conn=conn,
            max_results_per_provider=1,
        )

    repo_result = next(item for item in results if item["source_type"] == "github_repo")
    assert repo_result["raw"]["revision"] == revision
    selected_paths = {item["path"] for item in repo_result["raw"]["selected_files"]}
    assert "src/flashinfer_bench/apply.py" in selected_paths
    assert "src/flashinfer_bench/integrations/sglang.py" in selected_paths
    assert "src/flashinfer_bench/integrations/vllm.py" in selected_paths
    assert "assets/logo.png" not in selected_paths
    assert all(revision in url for url in fetched_raw)
    assert "src/flashinfer_bench/integrations/sglang.py" in repo_result["raw"]["body"]
    attempt = next(item for item in attempts if item.get("route") == "github_declared_repository")
    assert attempt["repository_snapshot_file_count"] == 3
    assert attempt["repository_snapshot_complete"] is True
    assert attempt["status"] == "pass"


def test_truncated_repository_snapshot_is_degraded_not_verified(
    tmp_path: Path,
    monkeypatch,
) -> None:
    repository = "https://github.com/example/large-repo"
    task = {
        "id": "task_truncated_repository_snapshot",
        "task_type": "reproduction_probe",
        "topic_id": "topic_large_repo",
        "query": "Inspect exact setup and verification code.",
        "privacy_scope": "public",
        "task_json": json.dumps({"evidence_targets": [repository]}),
    }

    def fake_github_fetch(url: str, *, headers: dict[str, str], timeout: float):
        if url.endswith("/readme"):
            body = b"# mutable readme"
            return {"content": base64.b64encode(body).decode(), "encoding": "base64"}
        if url.endswith("/commits/main"):
            return {"sha": "a" * 40}
        if "/git/trees/" in url:
            return {
                "sha": "tree-sha",
                "truncated": True,
                "tree": [
                    {"type": "blob", "path": "README.md", "size": 100},
                    {"type": "blob", "path": "verify.py", "size": 100},
                ],
            }
        return {
            "full_name": "example/large-repo",
            "html_url": repository,
            "default_branch": "main",
        }

    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop._github_fetch_json",
        fake_github_fetch,
    )
    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.fetch_public_url_bytes",
        lambda *_args, **_kwargs: b"# pinned file\nverification details\n" * 10,
    )
    monkeypatch.setattr("getinfo.intelligence.exploration_loop.PROVIDERS", {})
    db_path = init_sqlite(tmp_path / "truncated-repository-snapshot.sqlite")
    with sqlite3.connect(db_path) as conn:
        results, attempts = _collect_round_results(
            task["query"], task=task, conn=conn, max_results_per_provider=1
        )

    repository_result = next(item for item in results if item["source_type"] == "github_repo")
    attempt = next(item for item in attempts if item.get("route") == "github_declared_repository")
    assert attempt["status"] == "degraded"
    assert attempt["repository_snapshot_complete"] is False
    assert repository_result["raw"]["identity_verification"]["verified"] is False


def test_reproduction_probe_records_unavailable_environment_without_claiming_results(
    tmp_path: Path,
    monkeypatch,
) -> None:
    repository = "https://github.com/mit-han-lab/mlsys2026-flashinfer-contest"
    task = {
        "id": "task_reproduction_record",
        "task_type": "reproduction_probe",
        "topic_id": "topic_kernel_design_autoresearch",
        "query": "Produce one pinned minimal verification record.",
        "privacy_scope": "public",
        "task_json": json.dumps({"evidence_targets": [repository]}),
    }
    revision = "d" * 40
    readme_body = "# Reproduction\n```bash\npython verify.py --workload gemm\n```\n"

    def fake_github_fetch(url: str, *, headers: dict[str, str], timeout: float):
        if url.endswith("/readme"):
            return {
                "content": base64.b64encode(readme_body.encode()).decode(),
                "encoding": "base64",
                "html_url": repository + "/blob/main/README.md",
            }
        if url.endswith("/commits/main"):
            return {"sha": revision}
        if "/git/trees/" in url:
            return {
                "sha": "tree",
                "truncated": False,
                "tree": [{"type": "blob", "path": "README.md", "size": 100}],
            }
        return {
            "full_name": "mit-han-lab/mlsys2026-flashinfer-contest",
            "html_url": repository,
            "default_branch": "main",
        }

    commands: list[list[str]] = []

    def fake_prerequisite(command: list[str]) -> dict[str, object]:
        commands.append(command)
        return {
            "command": command,
            "exit_code": 127,
            "stdout": "",
            "stderr": f"{command[0]}: command not found",
            "started_at": "2026-07-22T00:00:00Z",
            "finished_at": "2026-07-22T00:00:01Z",
        }

    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop._github_fetch_json",
        fake_github_fetch,
    )
    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop._run_reproduction_prerequisite",
        fake_prerequisite,
        raising=False,
    )
    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.fetch_public_url_bytes",
        lambda *_args, **_kwargs: readme_body.encode(),
    )
    monkeypatch.setattr("getinfo.intelligence.exploration_loop.PROVIDERS", {})
    db_path = init_sqlite(tmp_path / "reproduction-record.sqlite")
    with sqlite3.connect(db_path) as conn:
        results, attempts = _collect_round_results(
            task["query"],
            task=task,
            conn=conn,
            max_results_per_provider=1,
        )

    assert not [item for item in results if item["source_type"] == "reproduction_record"]
    record = next(
        item for item in results if item["source_type"] == "environment_receipt"
    )
    assert record["raw"]["status"] == "environment_unavailable"
    assert record["raw"]["repository_revision"] == revision
    assert record["raw"]["documented_example_command"] == "python verify.py --workload gemm"
    assert record["raw"]["performance_claims"] == []
    assert commands[0][0] == "nvidia-smi"
    assert all("stdout_sha256" in item for item in record["raw"]["prerequisite_checks"])
    attempt = next(
        item for item in attempts if item.get("route") == "reproduction_environment_probe"
    )
    assert attempt["status"] == "blocked"
    assert record["raw"]["identity_verification"]["source_family_verified"] is False


def test_atomic_nonblocking_gaps_compile_into_separate_child_contracts() -> None:
    tasks = _compile_atomic_nonblocking_child_tasks(
        {
            "id": "task_parent_docs",
            "task_type": "source_document_reread",
            "query": "Read docs/agent-flow.md",
            "privacy_scope": "public",
            "priority": "p0",
        },
        [
            {
                "follow_up_nonblocking_gaps": [
                    "Repository commit history and issue-level implementation evidence",
                    "Downstream production adoption and serving integration",
                ]
            }
        ],
    )

    assert len(tasks) == 2
    assert {task["task_type"] for task in tasks} == {
        "source_document_backfill",
        "cross_source_validation",
    }
    assert all(task["contract_version"] == "atomic_exploration_v1" for task in tasks)
    assert all(task["success_criteria"] for task in tasks)
    assert all(task["non_goals"] for task in tasks)
    assert all(task["atomic_acceptance"]["minimum_distinct_urls"] == 1 for task in tasks)
    assert all(len(task["query"]) <= 240 for task in tasks)


def test_registered_expert_corpus_hydration_persists_exact_sources_without_ai(
    tmp_path: Path,
    monkeypatch,
) -> None:
    db_path = init_sqlite(tmp_path / "registered-hydration.sqlite")
    artifact_dir = tmp_path / "artifacts"
    now = utc_now()
    payload = {
        "generated_by": "expert_corpus.activate",
        "origin_run_id": "registered_hydration_run",
        "lens_id": "agent_trajectory_react_lens",
        "source_person_id": "person_shunyu_yao",
        "source_ids": ["src_react_paper", "src_react_repo"],
        "person_identity": {
            "canonical_name": "Shunyu Yao",
            "github_handles": ["ysymyth"],
        },
            "source_records": [
                {
                "id": "src_react_paper",
                "name": "ReAct",
                "url": "https://arxiv.org/abs/2210.03629",
                "type": "paper_index",
                "operator_evidence_roles": ["method", "contrasting"],
                "operator_evidence_confidence": 0.96,
            },
            {
                "id": "src_react_repo",
                "name": "ReAct Official Implementation",
                "url": "https://github.com/ysymyth/ReAct",
                "type": "github_repo",
                "operator_evidence_roles": ["method", "contrasting"],
                "operator_evidence_confidence": 0.96,
            },
        ],
    }
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute(
            """
            INSERT INTO research_topics (id, title, status, priority, raw_json, created_at, updated_at)
            VALUES ('topic_expert', 'Expert corpus', 'active', 'p0', '{}', ?, ?)
            """,
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO exploration_tasks
              (id, topic_id, parent_hypothesis_id, task_type, status, priority, privacy_scope,
               query, rationale, task_json, created_at, updated_at)
            VALUES ('task_registered_hydration', 'topic_expert', NULL,
                    'expert_corpus_backfill', 'queued', 'p0', 'public',
                    'bootstrap ReAct operator corpus', 'hydrate exact sources', ?, ?, ?)
            """,
            (json.dumps(payload, ensure_ascii=False), now, now),
        )
        conn.execute(
            """
            INSERT INTO expert_corpus_documents
              (id, lens_id, source_person_id, source_id, source_url, document_type,
               trust_tier, title, abstract_or_summary, text_chunk_ref,
               citation_metadata_json, raw_json, created_at, updated_at)
            VALUES ('seed_react_repo_doc', 'agent_trajectory_react_lens', 'person_shunyu_yao',
                    'src_react_repo', 'https://github.com/ysymyth/ReAct', 'code_profile',
                    'primary', 'ReAct Official Implementation', 'Registry seed only', NULL,
                    '{}', ?, ?, ?)
            """,
            (
                json.dumps(
                    {
                        "generated_by": "expert_corpus.activate",
                        "method_evidence_eligible": False,
                        "corpus_role": "registry_seed",
                    },
                    ensure_ascii=False,
                ),
                now,
                now,
            ),
        )
        conn.commit()

        monkeypatch.setattr(
            "getinfo.intelligence.exploration_loop._parse_arxiv_atom",
            lambda query, *, max_results=5: [
                {
                    "provider": "arxiv_api",
                    "title": "ReAct: Synergizing Reasoning and Acting in Language Models",
                    "url": "https://arxiv.org/abs/2210.03629",
                    "summary": "ReAct interleaves reasoning traces and actions but falls short when observations are unreliable.",
                    "source_type": "paper_index",
                    "raw": {"authors": ["Shunyu Yao"]},
                    "score_hint": 0.94,
                }
            ],
        )
        fetch_calls: dict[str, int] = {}

        def flaky_fetch(url, **_kwargs):
            fetch_calls[url] = fetch_calls.get(url, 0) + 1
            if "arxiv.org/html/2210.03629" in url:
                return (
                    "<article><h1>ReAct</h1><p>"
                    + (
                    "ReAct interleaves reasoning, action, "
                    "and observation in a grounded trajectory. The full paper compares "
                    "reasoning-only, action-only, and combined agents, documents search "
                    "errors, and reports benchmark limitations. "
                    ) * 30
                    + "</p></article>"
                )
            if fetch_calls[url] == 1:
                raise OSError("transient TLS EOF")
            return (
                "# ReAct\n\n"
                + (
                "This implementation records action and observation trajectories, "
                "tool boundaries, evaluation metrics, and known failure cases. It includes "
                "reproducible environment instructions, grounded observations, benchmark tasks, "
                "and a comparison between reasoning-only and reasoning-plus-action baselines. "
                ) * 30
            )

        monkeypatch.setattr(
            "getinfo.intelligence.exploration_loop.fetch_url_text",
            flaky_fetch,
        )
        monkeypatch.setattr("getinfo.intelligence.exploration_loop.time.sleep", lambda _delay: None)

        result = hydrate_registered_expert_corpus(
            conn,
            run_id="registered_hydration_run",
            artifact_dir=artifact_dir,
            origin_run_id="registered_hydration_run",
            lens_ids=("agent_trajectory_react_lens",),
            limit=3,
        )
        # Contract runs use sqlite3's default tuple rows. Replaying a partially
        # persisted hydration must update the existing corpus documents rather
        # than assuming sqlite3.Row or creating duplicates.
        conn.row_factory = None
        resumed_result = hydrate_registered_expert_corpus(
            conn,
            run_id="registered_hydration_run",
            artifact_dir=artifact_dir,
            origin_run_id="registered_hydration_run",
            lens_ids=("agent_trajectory_react_lens",),
            limit=3,
        )
        conn.row_factory = sqlite3.Row
        task_status = conn.execute(
            "SELECT status FROM exploration_tasks WHERE id='task_registered_hydration'"
        ).fetchone()[0]
        docs = conn.execute(
            """
            SELECT id, source_id, text_chunk_ref, raw_json
            FROM expert_corpus_documents
            WHERE lens_id='agent_trajectory_react_lens'
            """
        ).fetchall()
        source_document_count = conn.execute(
            """
            SELECT COUNT(*)
            FROM source_documents
            WHERE source_url IN (
              'https://arxiv.org/abs/2210.03629',
              'https://github.com/ysymyth/ReAct'
            )
            """
        ).fetchone()[0]
        source_chunk_count = conn.execute(
            """
            SELECT COUNT(*)
            FROM document_chunks dc
            JOIN source_documents sd ON sd.id=dc.document_id
            WHERE sd.source_url IN (
              'https://arxiv.org/abs/2210.03629',
              'https://github.com/ysymyth/ReAct'
            )
            """
        ).fetchone()[0]

    assert result["status"] == "pass"
    assert result["taskCount"] == 1
    assert result["documentCount"] == 2
    assert result["signatureCount"] == 2
    assert result["sourceDocumentCount"] >= 2
    assert result["documentChunkCount"] >= 2
    assert result["graphProjection"]["status"] == "pass"
    assert result["graphProjection"]["trustedDocumentCount"] == 2
    assert result["graphProjection"]["workEntityCount"] == 2
    assert result["agentSystemsBranchPack"]["status"] == "partial"
    assert result["agentSystemsBranchPack"]["coveredBranchCount"] >= 2
    assert result["agentSystemsBranchPack"]["queuedGapTaskCount"] == result[
        "agentSystemsBranchPack"
    ]["gapBranchCount"]
    assert result["aiCallCount"] == 0
    assert resumed_result["status"] == "pass"
    assert resumed_result["documentCount"] == 2
    assert resumed_result["signatureCount"] == 2
    repo_attempt = next(
        attempt
        for attempt in result["taskResults"][0]["attempts"]
        if attempt.get("source_id") == "src_react_repo"
    )
    assert repo_attempt["retry_count"] == 1
    assert task_status == "completed"
    assert {row["source_id"] for row in docs} == {"src_react_paper", "src_react_repo"}
    assert source_document_count >= 2
    assert source_chunk_count >= 2
    assert all(json.loads(row["raw_json"])["method_evidence_eligible"] for row in docs)
    upgraded_repo = next(row for row in docs if row["source_id"] == "src_react_repo")
    assert upgraded_repo["id"] == "seed_react_repo_doc"
    assert upgraded_repo["text_chunk_ref"]
    assert json.loads(upgraded_repo["raw_json"])["upgraded_from_registry_seed"] is True
    assert Path(result["artifactPath"]).exists()


def test_agent_systems_gap_hydration_builds_domain_evidence_without_polluting_person_corpus(
    tmp_path: Path,
    monkeypatch,
) -> None:
    db_path = init_sqlite(tmp_path / "agent-systems-gap.sqlite")
    artifact_dir = tmp_path / "artifacts"
    now = utc_now()
    payload = {
        "generated_by": "agent_systems_branch_pack",
        "lens_id": "agent_trajectory_react_lens",
        "ontology_branch_id": "multi_agent_coordination",
        "source_records": [
                {
                    "id": "src_multiagent_debate_paper",
                    "name": "Improving Factuality and Reasoning in Language Models through Multiagent Debate",
                    "url": "https://arxiv.org/abs/2305.14325",
                    "type": "paper_index",
                },
                {
                    "id": "src_autogen_paper",
                    "name": "AutoGen: Enabling Next-Gen LLM Applications via Multi-Agent Conversation",
                    "url": "https://arxiv.org/abs/2308.08155",
                    "type": "paper_index",
                },
            ],
    }
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute(
            """
            INSERT INTO research_topics (id, title, status, priority, raw_json, created_at, updated_at)
            VALUES ('topic_agent_systems', 'Agent Systems', 'active', 'p0', '{}', ?, ?)
            """,
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO exploration_tasks
              (id, topic_id, parent_hypothesis_id, task_type, status, priority,
               privacy_scope, query, rationale, task_json, created_at, updated_at)
            VALUES ('task_multiagent_gap', 'topic_agent_systems', NULL,
                    'agent_systems_branch_backfill', 'queued', 'p0', 'public',
                    'multi-agent debate primary paper', 'fill branch gap', ?, ?, ?)
            """,
            (json.dumps(payload), now, now),
        )
        conn.commit()

        monkeypatch.setattr(
            "getinfo.intelligence.exploration_loop._parse_arxiv_atom",
            lambda query, *, max_results=5: [
                {
                    "provider": "arxiv_api",
                    "title": "Improving Factuality and Reasoning in Language Models through Multiagent Debate",
                    "url": "https://arxiv.org/abs/2305.14325",
                    "summary": "Multiple language model instances debate over several rounds.",
                    "source_type": "paper_index",
                    "raw": {"authors": ["Yilun Du", "Shuang Li"]},
                    "published_at": "2023-05-23T17:55:11Z",
                    "score_hint": 0.97,
                },
                {
                    "provider": "arxiv_api",
                    "title": "AutoGen: Enabling Next-Gen LLM Applications via Multi-Agent Conversation",
                    "url": "https://arxiv.org/abs/2308.08155",
                    "summary": "A framework for orchestrating multi-agent conversations.",
                    "source_type": "paper_index",
                    "raw": {"authors": ["Qingyun Wu", "Gagan Bansal"]},
                    "published_at": "2023-08-16T08:05:46Z",
                    "score_hint": 0.97,
                },
            ],
        )
        monkeypatch.setattr(
            "getinfo.intelligence.exploration_loop.fetch_url_text",
            lambda _url, **_kwargs: (
                "<article><h1>Multiagent Debate</h1><p>"
                + "Multiple independent language model agents propose answers, exchange "
                "arguments over repeated rounds, and are evaluated against direct answering "
                "and factuality baselines. The study measures reasoning accuracy, factuality, "
                "and failure under correlated errors. "
                * 10
                + "</p></article>"
            ),
        )

        result = hydrate_agent_systems_branch_gaps(
            conn,
            run_id="agent-systems-gap-run",
            artifact_dir=artifact_dir,
            ontology_path=(
                Path(__file__).resolve().parents[2]
                / "config"
                / "agent-systems-ontology.yaml"
            ),
            lens_id="agent_trajectory_react_lens",
        )
        task_status = conn.execute(
            "SELECT status FROM exploration_tasks WHERE id='task_multiagent_gap'"
        ).fetchone()[0]
        expert_count = conn.execute("SELECT COUNT(*) FROM expert_corpus_documents").fetchone()[0]
        source_count = conn.execute("SELECT COUNT(*) FROM source_documents").fetchone()[0]
        chunk_count = conn.execute("SELECT COUNT(*) FROM document_chunks").fetchone()[0]

    coverage = {
        item["branch_id"]: item for item in result["agentSystemsBranchPack"]["branchCoverage"]
    }
    assert result["status"] == "partial"
    assert result["completedTaskCount"] == 1
    assert result["aiCallCount"] == 0
    assert task_status == "completed"
    assert expert_count == 0
    assert source_count == 2
    assert chunk_count >= 4
    assert coverage["multi_agent_coordination"]["status"] == "covered"
    assert Path(result["artifactPath"]).exists()


def test_agent_systems_gap_hydration_cannot_pass_while_branch_pack_is_partial(
    tmp_path: Path,
    monkeypatch,
) -> None:
    db_path = init_sqlite(tmp_path / "agent-systems-partial.sqlite")
    artifact_dir = tmp_path / "artifacts"
    now = utc_now()
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute(
            """
            INSERT INTO research_topics (id, title, status, priority, raw_json, created_at, updated_at)
            VALUES ('topic_agent_systems', 'Agent Systems', 'active', 'p0', '{}', ?, ?)
            """,
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO exploration_tasks
              (id, topic_id, parent_hypothesis_id, task_type, status, priority,
               privacy_scope, query, rationale, task_json, created_at, updated_at)
            VALUES ('task_partial_gap', 'topic_agent_systems', NULL,
                    'agent_systems_branch_backfill', 'queued', 'p0', 'public',
                    'partial branch', 'exercise final coverage gate', '{}', ?, ?)
            """,
            (now, now),
        )
        monkeypatch.setattr(
            "getinfo.intelligence.exploration_loop._hydrate_expert_source_records",
            lambda _task: ([{"url": "https://example.com/primary"}], []),
        )
        monkeypatch.setattr(
            "getinfo.intelligence.exploration_loop._insert_result_evidence",
            lambda *_args, **_kwargs: ("raw_fixture", "norm_fixture"),
        )
        monkeypatch.setattr(
            "getinfo.intelligence.exploration_loop.build_agent_systems_branch_pack",
            lambda *_args, **_kwargs: {
                "status": "partial",
                "coveredBranchCount": 7,
                "gapBranchCount": 1,
                "branchCoverage": [],
            },
        )

        result = hydrate_agent_systems_branch_gaps(
            conn,
            run_id="agent-systems-partial-run",
            artifact_dir=artifact_dir,
            ontology_path=(
                Path(__file__).resolve().parents[2]
                / "config"
                / "agent-systems-ontology.yaml"
            ),
            lens_id="agent_trajectory_react_lens",
        )

    assert result["completedTaskCount"] == 1
    assert result["agentSystemsBranchPack"]["status"] == "partial"
    assert result["status"] == "partial"


def test_expert_corpus_collection_hydrates_registry_urls_before_search(
    tmp_path: Path,
    monkeypatch,
) -> None:
    task = {
        "id": "task_direct_expert_source",
        "task_type": "expert_corpus_backfill",
        "topic_id": "topic_expert",
        "query": "Andrej Karpathy papers blog talks GitHub scholar",
        "task_json": json.dumps(
            {
                "lens_id": "minimal_builder_systems_lens",
                "source_person_id": "person_andrej_karpathy",
                "person_identity": {
                    "canonical_name": "Andrej Karpathy",
                    "github_handles": ["karpathy"],
                },
                    "source_records": [
                        {
                            "id": "src_karpathy_recipe_nn",
                            "name": "A Recipe for Training Neural Networks",
                            "url": "https://karpathy.github.io/2019/04/25/recipe/",
                            "type": "blog_post",
                            "source_role": "method",
                    }
                ],
                "provider_hints": ["brave_web", "github_repos", "arxiv_api", "openalex"],
            }
        ),
    }
    fetched_urls: list[str] = []
    called_providers: list[str] = []

    def fake_fetch(url: str, *, timeout: float = 20.0, headers=None) -> str:
        fetched_urls.append(url)
        return """
        <html><head><title>Andrej Karpathy</title></head><body>
        <main><h1>Neural networks from scratch</h1>
        <p>Build the smallest useful training loop, inspect the failure trace,
        evaluate the baseline, and explain each mechanism before scaling it.</p>
        <p>The experiments compare a minimal prototype against a larger system.</p>
        </main></body></html>
        """

    def empty_provider(name: str):
        def run(query: str, *, max_results: int = 5):
            called_providers.append(name)
            return []

        return run

    monkeypatch.setattr("getinfo.intelligence.exploration_loop.fetch_url_text", fake_fetch)
    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.PROVIDERS",
        {
            name: empty_provider(name)
            for name in ("brave_web", "hn_algolia", "github_repos", "arxiv_api", "openalex")
        },
    )
    db_path = init_sqlite(tmp_path / "direct-source.sqlite")
    with sqlite3.connect(db_path) as conn:
        results, attempts = _collect_round_results(
            task["query"],
            task=task,
            conn=conn,
            max_results_per_provider=2,
        )

    direct = [item for item in results if item["provider"] == "direct_source_fetch"]
    assert fetched_urls == ["https://karpathy.github.io/2019/04/25/recipe/"]
    assert len(direct) == 1
    assert direct[0]["url"] == "https://karpathy.github.io/2019/04/25/recipe/"
    assert "smallest useful training loop" in direct[0]["raw"]["body"]
    assert attempts[0]["provider"] == "direct_source_fetch"
    assert "arxiv_api" not in called_providers
    assert "openalex" not in called_providers


def test_expert_corpus_hydrates_exact_arxiv_source_by_identifier(tmp_path: Path, monkeypatch) -> None:
    task = {
        "id": "task_exact_arxiv_source",
        "task_type": "expert_corpus_backfill",
        "topic_id": "topic_expert",
        "query": "Shunyu Yao ReAct agent trajectory",
        "task_json": json.dumps(
            {
                "lens_id": "agent_trajectory_react_lens",
                "source_person_id": "person_shunyu_yao",
                "person_identity": {"canonical_name": "Shunyu Yao"},
                "source_records": [
                    {
                        "id": "src_react_paper",
                        "name": "ReAct",
                        "url": "https://arxiv.org/abs/2210.03629",
                        "type": "paper_index",
                        "source_role": "authored_primary_paper",
                    }
                ],
            }
        ),
    }
    arxiv_queries: list[str] = []
    fetched_urls: list[str] = []

    def exact_arxiv(query: str, *, max_results: int = 5):
        arxiv_queries.append(query)
        return [
            {
                "provider": "arxiv_api",
                "title": "ReAct: Synergizing Reasoning and Acting in Language Models",
                "url": "http://arxiv.org/abs/2210.03629v3",
                "summary": "ReAct interleaves reasoning traces and actions, with experiments on knowledge and interactive decision tasks.",
                "source_type": "paper_index",
                "raw": {
                    "authors": ["Shunyu Yao"],
                    "identity_verification": {
                        "authority": "provider_api_verified",
                        "verified": True,
                        "independence_group": "paper:arxiv:2210.03629",
                        "source_family": "paper_index",
                        "source_family_verified": True,
                    },
                },
                "score_hint": 0.9,
            }
        ]

    monkeypatch.setattr("getinfo.intelligence.exploration_loop._parse_arxiv_atom", exact_arxiv)

    def fetch_fulltext(url: str, **_kwargs) -> str:
        fetched_urls.append(url)
        return """
        <html><body><article>
        <h1>ReAct: Synergizing Reasoning and Acting in Language Models</h1>
        <section><h2>Method</h2><p>FULLTEXT_SENTINEL ReAct alternates a thought,
        an environment action, and a grounded observation. The trajectory updates
        the plan after every observation and exposes tool failures.</p></section>
        <section><h2>Experiments</h2><p>HotpotQA compares Standard, CoT, Act,
        ReAct, and ReAct plus CoT self-consistency under the same Wikipedia API.</p></section>
        <section><h2>Limitations</h2><p>Search errors can still dominate failures.</p></section>
        </article></body></html>
        """

    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.fetch_url_text",
        fetch_fulltext,
    )
    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.PROVIDERS",
        {name: (lambda query, *, max_results=5: []) for name in ("brave_web", "hn_algolia", "github_repos", "arxiv_api", "openalex")},
    )
    db_path = init_sqlite(tmp_path / "exact-arxiv.sqlite")
    with sqlite3.connect(db_path) as conn:
        results, attempts = _collect_round_results(
            task["query"],
            task=task,
            conn=conn,
            max_results_per_provider=2,
        )

    direct = [item for item in results if item["provider"] == "direct_source_fetch"]
    assert arxiv_queries == ["id:2210.03629"]
    assert fetched_urls == ["https://arxiv.org/html/2210.03629"]
    assert len(direct) == 1
    assert direct[0]["url"] == "https://arxiv.org/abs/2210.03629"
    assert "FULLTEXT_SENTINEL" in direct[0]["raw"]["body"]
    assert direct[0]["raw"]["fulltext_status"] == "pass"
    assert attempts[0]["route"] == "arxiv_exact_fulltext"
    assert attempts[0]["status"] == "pass"


def test_direct_source_text_preserves_long_paper_tail() -> None:
    paragraphs = "".join(
        f"<p>Section {index}: grounded agent evidence and benchmark detail.</p>"
        for index in range(1200)
    )
    text = _direct_source_text(
        f"<html><body><article>{paragraphs}<p>FINAL_LIMITATIONS_SENTINEL</p></article></body></html>"
    )

    assert len(text) > 50_000
    assert "FINAL_LIMITATIONS_SENTINEL" in text


def test_expert_corpus_hydrates_registered_pdf_as_page_addressable_fulltext(
    tmp_path: Path, monkeypatch
) -> None:
    task = {
        "id": "task_exact_pdf_source",
        "task_type": "expert_corpus_backfill",
        "topic_id": "topic_expert",
        "query": "Shunyu Yao language agents thesis",
        "task_json": json.dumps(
            {
                "lens_id": "agent_trajectory_react_lens",
                "source_person_id": "person_shunyu_yao",
                "person_identity": {"canonical_name": "Shunyu Yao"},
                "source_records": [
                    {
                        "id": "src_shunyu_language_agents_thesis",
                        "name": "Language Agents: From Next-Token Prediction to Digital Automation",
                        "url": "https://ysymyth.github.io/papers/Dissertation-finalized.pdf",
                        "type": "paper",
                        "source_role": "authored_primary_thesis",
                    }
                ],
            }
        ),
    }
    pdf_bytes = b"%PDF-1.7 fixture bytes"
    requested_urls: list[str] = []

    def fetch_pdf(url: str, **_kwargs) -> bytes:
        requested_urls.append(url)
        return pdf_bytes

    monkeypatch.setattr("getinfo.intelligence.exploration_loop.fetch_public_url_bytes", fetch_pdf)
    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop._extract_pdf_document",
        lambda data, *, max_pages=80: (
            "[Page 1]\nLanguage Agents defines digital automation environments and "
            "their observation-action interfaces.\n\n[Page 72]\nReAct interleaves "
            "language reasoning, tool actions, and environment observations.\n\n"
            "[Page 140]\nThe thesis documents benchmark assumptions, failure modes, "
            "and limits of i.i.d. evaluation."
        ),
    )
    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.fetch_url_text",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("PDF evidence must use the binary extractor")
        ),
    )
    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.PROVIDERS",
        {
            name: (lambda query, *, max_results=5: [])
            for name in ("brave_web", "hn_algolia", "github_repos", "arxiv_api", "openalex")
        },
    )
    db_path = init_sqlite(tmp_path / "exact-pdf.sqlite")
    with sqlite3.connect(db_path) as conn:
        results, attempts = _collect_round_results(
            task["query"], task=task, conn=conn, max_results_per_provider=2
        )

    direct = [item for item in results if item["provider"] == "direct_source_fetch"]
    assert requested_urls == [
        "https://ysymyth.github.io/papers/Dissertation-finalized.pdf"
    ]
    assert len(direct) == 1
    assert "[Page 72]" in direct[0]["raw"]["body"]
    assert direct[0]["raw"]["fulltext_status"] == "pass"
    assert direct[0]["raw"]["content_sha256"] == hashlib.sha256(pdf_bytes).hexdigest()
    assert attempts[0]["route"] == "registered_pdf_fulltext"
    assert attempts[0]["status"] == "pass"


@pytest.mark.parametrize(
    "task_type",
    ("source_document_reread", "reproduction_probe"),
)
def test_source_document_reread_fetches_named_github_files(
    tmp_path: Path,
    monkeypatch,
    task_type: str,
) -> None:
    task = {
        "id": "task_exact_github_documents",
        "task_type": task_type,
        "topic_id": "topic_kernel_design",
        "query": (
            "site:github.com/mit-han-lab/kernel-design-agents "
            "docs/agent-flow.md prompts/basic-flow.md CLAUDE.md coder verifier"
        ),
        "privacy_scope": "public",
        "task_json": "{}",
    }
    requested_urls: list[str] = []
    bodies = {
        "docs/agent-flow.md": "# Agent Flow\nCoder implements; verifier checks acceptance criteria.",
        "prompts/basic-flow.md": "# Basic Flow\nIterate, benchmark, and backtrack on failure.",
        "CLAUDE.md": "# Repository Rules\nDo not change the baseline or skip workloads.",
    }

    def fake_github_fetch(url: str, *, headers: dict[str, str], timeout: float):
        requested_urls.append(url)
        path = urllib.parse.unquote(url.rsplit("/contents/", 1)[-1])
        body = bodies[path]
        return {
            "name": path.rsplit("/", 1)[-1],
            "path": path,
            "html_url": f"https://github.com/mit-han-lab/kernel-design-agents/blob/main/{path}",
            "content": base64.b64encode(body.encode("utf-8")).decode("ascii"),
            "encoding": "base64",
            "sha": hashlib.sha1(body.encode("utf-8")).hexdigest(),
        }

    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop._github_fetch_json",
        fake_github_fetch,
    )
    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.PROVIDERS",
        {
            name: (lambda query, *, max_results=5: [])
            for name in (
                "brave_web",
                "bing_rss",
                "hn_algolia",
                "github_repos",
                "arxiv_api",
                "openalex",
            )
        },
    )
    db_path = init_sqlite(tmp_path / f"exact-github-documents-{task_type}.sqlite")
    with sqlite3.connect(db_path) as conn:
        results, attempts = _collect_round_results(
            task["query"],
            task=task,
            conn=conn,
            max_results_per_provider=2,
        )

    direct = [item for item in results if item["provider"] == "direct_source_fetch"]
    errors = [item for item in attempts if item.get("status") == "error"]
    assert not errors, [item.get("error") for item in errors]
    assert len(direct) == 3, attempts
    assert {item["raw"]["path"] for item in direct} == set(bodies)
    assert all(item["source_type"] == "source_document" for item in direct)
    assert all(item["raw"]["identity_verification"]["verified"] for item in direct)
    assert all(item["raw"]["git_blob_sha"] for item in direct)
    assert all(item["raw"]["source_bytes_sha256"] for item in direct)
    assert all(item["raw"]["immutable_source_url"] for item in direct)
    assert all(item["raw"]["body"] == bodies[item["raw"]["path"]] for item in direct)
    assert [item["route"] for item in attempts[:3]] == [
        "github_exact_document",
        "github_exact_document",
        "github_exact_document",
    ]
    assert all("/contents/" in url for url in requested_urls)


def test_exploration_source_artifact_preserves_direct_document_body(
    tmp_path: Path,
) -> None:
    body = "# Agent Flow\n\n1. Coder implements.\n2. Verifier checks every workload."
    db_path = init_sqlite(tmp_path / "artifact-body.sqlite")
    with sqlite3.connect(db_path) as conn:
        _write_result_artifact(
            conn,
            run_id="artifact-body-run",
            artifact_dir=tmp_path,
            raw_event_id="raw_exact_document",
            task_id="task_exact_document",
            result={
                "provider": "direct_source_fetch",
                "title": "agent-flow.md",
                "url": "https://github.com/example/repo/blob/main/docs/agent-flow.md",
                "summary": "short search-style summary",
                "raw": {"body": body},
            },
        )
        row = conn.execute(
            "SELECT uri FROM artifacts WHERE raw_event_id='raw_exact_document'"
        ).fetchone()

    rendered = Path(row[0]).read_text(encoding="utf-8")
    assert body in rendered
    assert "short search-style summary" not in rendered


def test_named_github_file_falls_back_to_raw_when_api_is_rate_limited(
    tmp_path: Path,
    monkeypatch,
) -> None:
    task = {
        "id": "task_exact_github_raw_fallback",
        "task_type": "reproduction_probe",
        "topic_id": "topic_kernel_design",
        "query": (
            "site:github.com/mit-han-lab/kernel-design-agents "
            "docs/agent-flow.md"
        ),
        "privacy_scope": "public",
        "task_json": "{}",
    }
    body = "# Agent Flow\n\nCoder implements; verifier checks the fixed baseline."
    requested_urls: list[str] = []

    def rate_limited(*_args, **_kwargs):
        raise urllib.error.HTTPError(
            "https://api.github.com/fixture",
            403,
            "rate limit exceeded",
            {},
            None,
        )

    def fake_fetch(
        url: str,
        *,
        timeout: float = 20.0,
        headers=None,
        max_bytes: int = 0,
    ) -> bytes:
        requested_urls.append(url)
        return body.encode("utf-8")

    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop._github_fetch_json",
        rate_limited,
    )
    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.fetch_public_url_bytes",
        fake_fetch,
    )
    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.PROVIDERS",
        {
            name: (lambda query, *, max_results=5: [])
            for name in (
                "brave_web",
                "bing_rss",
                "hn_algolia",
                "github_repos",
                "arxiv_api",
                "openalex",
            )
        },
    )
    db_path = init_sqlite(tmp_path / "exact-github-raw-fallback.sqlite")
    with sqlite3.connect(db_path) as conn:
        results, attempts = _collect_round_results(
            task["query"],
            task=task,
            conn=conn,
            max_results_per_provider=2,
        )

    direct = [item for item in results if item["provider"] == "direct_source_fetch"]
    assert requested_urls == [
        "https://raw.githubusercontent.com/mit-han-lab/kernel-design-agents/HEAD/docs/agent-flow.md"
    ]
    assert len(direct) == 1
    assert direct[0]["raw"]["body"] == body
    assert direct[0]["raw"]["fetch_route"] == "github_raw_document_fallback"
    assert attempts[0]["status"] == "degraded"
    assert attempts[0]["route"] == "github_raw_document_fallback"
    assert "403" in attempts[0]["api_error"]
    assert direct[0]["raw"]["identity_verification"]["source_family_verified"] is False
    assert direct[0]["raw"]["source_bytes_sha256"]


def test_exact_github_cache_adds_new_follow_up_path(
    tmp_path: Path,
    monkeypatch,
) -> None:
    task = {
        "id": "task_exact_github_follow_up",
        "task_type": "source_document_reread",
        "topic_id": "topic_kernel_design",
        "query": "https://github.com/example/repo docs/a.md",
        "privacy_scope": "public",
        "task_json": "{}",
    }
    calls: list[str] = []

    def fake_github_fetch(url: str, *, headers: dict[str, str], timeout: float):
        path = urllib.parse.unquote(url.rsplit("/contents/", 1)[-1])
        calls.append(path)
        body = (f"# {path}\n" + "grounded content\n" * 20).encode()
        return {
            "path": path,
            "html_url": f"https://github.com/example/repo/blob/main/{path}",
            "content": base64.b64encode(body).decode(),
            "encoding": "base64",
            "sha": hashlib.sha1(body).hexdigest(),
        }

    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop._github_fetch_json",
        fake_github_fetch,
    )
    monkeypatch.setattr("getinfo.intelligence.exploration_loop.PROVIDERS", {})
    db_path = init_sqlite(tmp_path / "github-follow-up-cache.sqlite")
    with sqlite3.connect(db_path) as conn:
        _collect_round_results(
            task["query"], task=task, conn=conn, max_results_per_provider=1
        )
        results, attempts = _collect_round_results(
            "Read the additional exact file docs/b.md",
            task=task,
            conn=conn,
            max_results_per_provider=1,
        )

    assert calls == ["docs/a.md", "docs/b.md"]
    assert {item["raw"]["path"] for item in results if item["source_type"] == "source_document"} == {
        "docs/a.md",
        "docs/b.md",
    }
    assert any(item.get("cache_hit") and item.get("path") == "docs/a.md" for item in attempts)


def test_exact_github_paths_do_not_bind_across_multiple_repositories(
    tmp_path: Path,
    monkeypatch,
) -> None:
    task = {
        "id": "task_ambiguous_github_paths",
        "task_type": "source_document_reread",
        "topic_id": "topic_kernel_design",
        "query": "Read the declared exact repository documents.",
        "privacy_scope": "public",
        "task_json": json.dumps(
            {
                "evidence_targets": [
                    "https://github.com/example/repo-a",
                    "https://github.com/example/repo-b",
                    "docs/agent-flow.md",
                ]
            }
        ),
    }
    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop._github_fetch_json",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("ambiguous paths must not be fetched")
        ),
    )
    monkeypatch.setattr("getinfo.intelligence.exploration_loop.PROVIDERS", {})
    db_path = init_sqlite(tmp_path / "ambiguous-github-paths.sqlite")
    with sqlite3.connect(db_path) as conn:
        results, attempts = _collect_round_results(
            task["query"], task=task, conn=conn, max_results_per_provider=1
        )

    assert not [item for item in results if item["source_type"] == "source_document"]
    assert any(
        item.get("error") == "ambiguous_repository_path_binding"
        for item in attempts
    )


@pytest.mark.parametrize(
    "task_type",
    ("paper_lineage_search", "source_document_reread", "reproduction_probe"),
)
def test_paper_lineage_fetches_exact_arxiv_fulltext(
    tmp_path: Path,
    monkeypatch,
    task_type: str,
) -> None:
    task = {
        "id": "task_exact_arxiv_fulltext",
        "task_type": task_type,
        "topic_id": "topic_flashinfer",
        "query": "arXiv 2501.01005 FlashInfer full text references lineage",
        "privacy_scope": "public",
        "task_json": "{}",
    }
    fulltext = (
        "Abstract\n\nFlashInfer is a serving kernel library.\n\n"
        "Method\n\nThe JIT template composes attention variants.\n\n"
        "References\n\n[1] Prior serving system."
    ) * 20
    fetched: list[tuple[str, str]] = []

    def fake_fulltext(method: str, url: str):
        fetched.append((method, url))
        return fulltext, {"extractor": "fixture_html", "bytes": len(fulltext)}

    monkeypatch.setattr(
        "getinfo.intelligence.document_grounding._fetch_publication_text",
        fake_fulltext,
    )
    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.PROVIDERS",
        {
            name: (lambda query, *, max_results=5: [])
            for name in (
                "brave_web",
                "bing_rss",
                "hn_algolia",
                "github_repos",
                "arxiv_api",
                "openalex",
            )
        },
    )
    db_path = init_sqlite(tmp_path / f"exact-arxiv-fulltext-{task_type}.sqlite")
    with sqlite3.connect(db_path) as conn:
        results, attempts = _collect_round_results(
            task["query"],
            task=task,
            conn=conn,
            max_results_per_provider=2,
        )

    direct = [item for item in results if item["provider"] == "direct_source_fetch"]
    assert fetched == [("arxiv_html_fulltext", "https://arxiv.org/html/2501.01005")]
    assert len(direct) == 1
    assert direct[0]["source_type"] == "paper_fulltext"
    assert direct[0]["raw"]["body"] == fulltext
    assert direct[0]["raw"]["identity_verification"]["verified"] is True
    assert attempts[0]["route"] == "arxiv_exact_fulltext"


def test_exact_arxiv_cache_adds_new_follow_up_identifier(
    tmp_path: Path,
    monkeypatch,
) -> None:
    task = {
        "id": "task_exact_arxiv_follow_up",
        "task_type": "paper_lineage_search",
        "topic_id": "topic_agents",
        "query": "Read arXiv 2210.03629v3",
        "privacy_scope": "public",
        "task_json": "{}",
    }
    calls: list[str] = []

    def fake_fulltext(method: str, url: str):
        calls.append(url)
        return ((f"Full text from {url}.\n" * 80), {"extractor": "fixture"})

    monkeypatch.setattr(
        "getinfo.intelligence.document_grounding._fetch_publication_text",
        fake_fulltext,
    )
    monkeypatch.setattr("getinfo.intelligence.exploration_loop.PROVIDERS", {})
    db_path = init_sqlite(tmp_path / "arxiv-follow-up-cache.sqlite")
    with sqlite3.connect(db_path) as conn:
        _collect_round_results(
            task["query"], task=task, conn=conn, max_results_per_provider=1
        )
        results, attempts = _collect_round_results(
            "Read additional paper arXiv 2305.10601v2",
            task=task,
            conn=conn,
            max_results_per_provider=1,
        )

    assert calls == [
        "https://arxiv.org/html/2210.03629v3",
        "https://arxiv.org/html/2305.10601v2",
    ]
    assert {
        item["raw"]["arxiv_id"]
        for item in results
        if item["source_type"] == "paper_fulltext"
    } == {"2210.03629v3", "2305.10601v2"}
    assert any(
        item.get("cache_hit") and item.get("arxiv_id") == "2210.03629v3"
        for item in attempts
    )


def test_ai_evidence_pack_prioritizes_and_samples_fulltext() -> None:
    body = (
        "ABSTRACT_MARKER "
        + "a" * 4000
        + " METHOD_MARKER "
        + "b" * 4000
        + " REFERENCES_MARKER"
    )
    items = _analysis_evidence_pack_items(
        [
            {
                "provider": "web_search",
                "title": "Search result",
                "url": "https://example.com/search",
                "summary": "short discovery snippet",
                "source_type": "web_search",
                "raw": {},
            },
            {
                "provider": "direct_source_fetch",
                "title": "Paper full text",
                "url": "https://arxiv.org/html/2501.01005",
                "summary": "abstract only",
                "source_type": "paper_fulltext",
                "raw": {"body": body},
            },
        ],
        limit=2,
        total_chars=2400,
        per_item_chars=1800,
    )

    assert items[0]["source_type"] == "paper_fulltext"
    excerpt = items[0]["content_excerpt"]
    assert "ABSTRACT_MARKER" in excerpt
    assert "METHOD_MARKER" in excerpt
    assert "REFERENCES_MARKER" in excerpt
    assert len(excerpt) <= 1900


@pytest.mark.parametrize(
    "task_type",
    ("benchmark_specification_search", "reproduction_probe"),
)
def test_benchmark_specification_fetches_exact_site_document(
    tmp_path: Path,
    monkeypatch,
    task_type: str,
) -> None:
    task = {
        "id": "task_exact_benchmark_docs",
        "task_type": task_type,
        "topic_id": "topic_flashinfer_bench",
        "query": (
            "site:bench.flashinfer.ai/docs llms.txt FlashInfer Trace schema "
            "dataset evaluator leaderboard"
        ),
        "privacy_scope": "public",
        "task_json": "{}",
    }
    body = "# FlashInfer-Bench documentation index\n" + "trace schema evaluator workload\n" * 80
    requested_urls: list[str] = []

    def fake_fetch(url: str, *, timeout: float = 20.0, headers=None) -> str:
        requested_urls.append(url)
        return body

    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.fetch_public_url_text",
        fake_fetch,
    )
    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.PROVIDERS",
        {
            name: (lambda query, *, max_results=5: [])
            for name in (
                "brave_web",
                "bing_rss",
                "hn_algolia",
                "github_repos",
                "arxiv_api",
                "openalex",
            )
        },
    )
    db_path = init_sqlite(tmp_path / f"exact-site-document-{task_type}.sqlite")
    with sqlite3.connect(db_path) as conn:
        results, attempts = _collect_round_results(
            task["query"],
            task=task,
            conn=conn,
            max_results_per_provider=2,
        )

    direct = [item for item in results if item["provider"] == "direct_source_fetch"]
    assert requested_urls == ["https://bench.flashinfer.ai/docs/llms.txt"]
    assert len(direct) == 1
    assert direct[0]["raw"]["body"] == body.strip()
    assert direct[0]["source_type"] == "source_document"
    assert attempts[0]["route"] == "exact_web_document"


def test_declared_extensionless_official_page_is_fetched_directly(
    tmp_path: Path,
    monkeypatch,
) -> None:
    url = "https://mlsys26.flashinfer.ai/"
    task = {
        "id": "task_official_contest_page",
        "task_type": "benchmark_methodology_audit",
        "topic_id": "topic_flashinfer_bench",
        "query": "Produce one official methodology specification.",
        "privacy_scope": "public",
        "task_json": json.dumps({"evidence_targets": [url]}),
    }
    requested_urls: list[str] = []

    def fake_fetch(target: str, *, timeout: float = 20.0, headers=None) -> str:
        requested_urls.append(target)
        return (
            "<html><main><h1>MLSys 2026 FlashInfer Contest</h1>"
            "<p>Correctness, speed, and win rate are evaluated.</p>"
            "<p>Official NVIDIA track methodology and submission policy.</p>"
            "</main></html>"
        ) * 4

    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.fetch_public_url_text",
        fake_fetch,
    )
    monkeypatch.setattr("getinfo.intelligence.exploration_loop.PROVIDERS", {})
    db_path = init_sqlite(tmp_path / "official-page.sqlite")
    with sqlite3.connect(db_path) as conn:
        results, attempts = _collect_round_results(
            task["query"],
            task=task,
            conn=conn,
            max_results_per_provider=1,
        )

    assert requested_urls == [url]
    official = [item for item in results if item.get("url") == url]
    assert len(official) == 1
    assert official[0]["source_type"] == "source_document"
    assert "Correctness, speed, and win rate" in official[0]["raw"]["body"]
    assert any(item.get("route") == "exact_web_document" for item in attempts)


def test_exact_web_document_cache_adds_new_follow_up_url(
    tmp_path: Path,
    monkeypatch,
) -> None:
    task = {
        "id": "task_exact_web_follow_up",
        "task_type": "source_document_reread",
        "topic_id": "topic_flashinfer_bench",
        "query": "site:bench.flashinfer.ai/docs llms.txt schema index",
        "privacy_scope": "public",
        "task_json": "{}",
    }
    bodies = {
        "https://bench.flashinfer.ai/docs/llms.txt": "# Index\n" + "schema index\n" * 20,
        "https://bench.flashinfer.ai/docs/flashinfer-trace/definition.md": (
            "# Definition\n" + "field schema and constraints\n" * 20
        ),
    }
    requested_urls: list[str] = []

    def fake_fetch(url: str, *, timeout: float = 20.0, headers=None) -> str:
        requested_urls.append(url)
        return bodies[url]

    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.fetch_public_url_text",
        fake_fetch,
    )
    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.PROVIDERS",
        {
            name: (lambda query, *, max_results=5: [])
            for name in (
                "brave_web",
                "bing_rss",
                "hn_algolia",
                "github_repos",
                "arxiv_api",
                "openalex",
            )
        },
    )
    db_path = init_sqlite(tmp_path / "exact-web-follow-up.sqlite")
    with sqlite3.connect(db_path) as conn:
        first_results, _ = _collect_round_results(
            task["query"], task=task, conn=conn, max_results_per_provider=2
        )
        second_results, second_attempts = _collect_round_results(
            (
                "Retrieve exact evidence from "
                "https://bench.flashinfer.ai/docs/flashinfer-trace/definition.md"
            ),
            task=task,
            conn=conn,
            max_results_per_provider=2,
        )

    assert requested_urls == list(bodies)
    assert any(item["url"].endswith("llms.txt") for item in first_results)
    assert any(item["url"].endswith("definition.md") for item in second_results)
    assert any(
        item.get("route") == "exact_web_document"
        and item.get("url", "").endswith("definition.md")
        for item in second_attempts
    )


def test_arxiv_exact_identifier_uses_id_list(monkeypatch) -> None:
    requested_urls: list[str] = []

    def fake_fetch_xml(url: str, *, timeout: float = 20.0):
        requested_urls.append(url)
        return ET.fromstring(
            """
            <feed xmlns="http://www.w3.org/2005/Atom">
              <entry>
                <id>http://arxiv.org/abs/2210.03629v3</id>
                <title>ReAct</title>
                <summary>Reasoning and acting in language models.</summary>
                <published>2022-10-06T00:00:00Z</published>
                <author><name>Shunyu Yao</name></author>
              </entry>
            </feed>
            """
        )

    monkeypatch.setattr("getinfo.intelligence.exploration_loop.fetch_xml", fake_fetch_xml)

    results = _parse_arxiv_atom("id:2210.03629", max_results=2)

    query = urllib.parse.parse_qs(urllib.parse.urlparse(requested_urls[0]).query)
    assert query["id_list"] == ["2210.03629"]
    assert "search_query" not in query
    assert results[0]["url"] == "http://arxiv.org/abs/2210.03629v3"
    assert (
        results[0]["raw"]["identity_verification"]["independence_group"]
        == "paper:arxiv:2210.03629"
    )


def test_expert_profile_and_generic_index_are_discovery_evidence_only() -> None:
    person_identity = {
        "canonical_name": "Kaiming He",
        "aliases": [],
        "github_handles": [],
    }
    for source in (
        {
            "id": "src_kaiming_he_mit",
            "url": "https://people.csail.mit.edu/kaiming/",
            "type": "official_lab_profile",
            "operator_evidence_roles": ["method", "contrasting"],
        },
        {
            "id": "src_kaiming_he_papers",
            "url": "https://openalex.org/",
            "type": "paper_author_watch",
            "operator_evidence_roles": ["method", "contrasting"],
        },
    ):
        qualification = _expert_result_qualification(
            {
                "provider": "direct_source_fetch",
                "title": "Kaiming He profile",
                "url": source["url"],
                "summary": "Kaiming He papers and affiliations",
                "source_type": source["type"],
                "raw": {
                    "identity_verification": {
                        "authority": "operator_verified",
                        "verified": True,
                        "independence_group": f"registry:{source['id']}",
                        "source_family": source["type"],
                        "source_family_verified": True,
                    }
                },
            },
            {"person_identity": person_identity, "source_records": [source]},
        )

        assert qualification["identity_strength"] == "verified"
        assert qualification["method_evidence_eligible"] is False
        assert qualification["corpus_role"] == "profile_or_discovery_evidence"


def test_expert_identity_gate_quarantines_known_same_name_profile() -> None:
    qualification = _expert_result_qualification(
        {
            "provider": "brave_web",
            "title": "Shunyu Yao",
            "url": "https://shunyuyao.com/",
            "summary": "University of Sydney student profile",
            "source_type": "personal_homepage",
            "raw": {},
        },
        {
            "person_identity": {
                "canonical_name": "Shunyu Yao",
                "aliases": [],
                "github_handles": ["ysymyth"],
                "rejected_domains": [
                    "shunyuyao.com",
                    "sy-yao.com",
                    "shunyuyao.github.io",
                ],
                "anchor_work_ids": ["arxiv:2210.03629"],
                "anchor_titles": [
                    "ReAct: Synergizing Reasoning and Acting in Language Models"
                ],
                "topic_terms": ["language agents", "tool use", "ReAct"],
            },
            "source_records": [],
        },
    )

    assert qualification["identity_gate_status"] == "quarantined"
    assert qualification["identity_strength"] == "rejected"
    assert qualification["method_evidence_eligible"] is False
    assert qualification["corpus_role"] == "identity_collision_quarantine"
    assert "known_identity_collision_domain" in qualification["identity_rejection_reasons"]


def test_expert_identity_gate_quarantines_openalex_merged_unrelated_work() -> None:
    qualification = _expert_result_qualification(
        {
            "provider": "openalex",
            "title": "Non-Hermitian wormholes and quantum transport",
            "url": "https://openalex.org/W9999999999",
            "summary": "A condensed-matter physics result unrelated to language agents.",
            "source_type": "paper_index",
            "raw": {
                "authorships": [
                    {
                        "author": {
                            "id": "https://openalex.org/A5034251656",
                            "display_name": "Shunyu Yao",
                        }
                    },
                    {"author": {"display_name": "Unrelated Physicist"}},
                ],
                "ids": {"openalex": "https://openalex.org/W9999999999"},
                "identity_verification": {
                    "authority": "openalex_author_id",
                    "verified": True,
                    "independence_group": "openalex:A5034251656",
                    "source_family": "paper_index",
                    "source_family_verified": True,
                },
            },
        },
        {
            "person_identity": {
                "canonical_name": "Shunyu Yao",
                "aliases": [],
                "openalex_author_ids": ["A5034251656"],
                "github_handles": ["ysymyth"],
                "anchor_work_ids": ["arxiv:2210.03629", "arxiv:2305.10601"],
                "anchor_titles": [
                    "ReAct: Synergizing Reasoning and Acting in Language Models",
                    "Tree of Thoughts: Deliberate Problem Solving with Large Language Models",
                ],
                "anchor_coauthors": ["Karthik Narasimhan", "Dian Yu"],
                "topic_terms": ["language agent", "reasoning", "tool use", "ReAct"],
            },
            "source_records": [],
        },
    )

    assert qualification["identity_gate_status"] == "quarantined"
    assert qualification["identity_strength"] == "rejected"
    assert qualification["method_evidence_eligible"] is False
    assert qualification["corpus_role"] == "identity_collision_quarantine"
    assert "openalex_work_level_identity_mismatch" in qualification["identity_rejection_reasons"]


def test_expert_identity_gate_accepts_exact_anchor_work() -> None:
    source = {
        "id": "src_react_paper",
        "name": "ReAct: Synergizing Reasoning and Acting in Language Models",
        "url": "https://arxiv.org/abs/2210.03629",
        "type": "paper_index",
        "operator_evidence_confidence": 0.96,
    }
    qualification = _expert_result_qualification(
        {
            "provider": "openalex",
            "title": "ReAct: Synergizing Reasoning and Acting in Language Models",
            "url": "https://arxiv.org/abs/2210.03629",
            "summary": "Reasoning and acting with interleaved thought, action, and observation traces.",
            "source_type": "paper_index",
            "raw": {
                "authorships": [
                    {"author": {"display_name": "Shunyu Yao"}},
                    {"author": {"display_name": "Karthik Narasimhan"}},
                ],
                "ids": {
                    "openalex": "https://openalex.org/W4312985478",
                    "doi": "https://doi.org/10.48550/arxiv.2210.03629",
                },
                "identity_verification": {
                    "authority": "operator_verified",
                    "verified": True,
                    "independence_group": "paper:arxiv:2210.03629",
                    "source_family": "paper_index",
                    "source_family_verified": True,
                },
            },
        },
        {
            "person_identity": {
                "canonical_name": "Shunyu Yao",
                "aliases": [],
                "openalex_author_ids": ["A5034251656"],
                "github_handles": ["ysymyth"],
                "anchor_work_ids": ["arxiv:2210.03629"],
                "anchor_titles": [
                    "ReAct: Synergizing Reasoning and Acting in Language Models"
                ],
                "anchor_coauthors": ["Karthik Narasimhan"],
                "topic_terms": ["language agent", "reasoning", "tool use", "ReAct"],
            },
            "source_records": [source],
        },
    )

    assert qualification["identity_gate_status"] == "verified"
    assert qualification["identity_strength"] == "verified"
    assert qualification["method_evidence_eligible"] is True
    assert qualification["corpus_role"] == "verified_public_work"
    assert qualification["work_level_identity_signals"]["anchor_id_match"] is True
    assert qualification["work_level_identity_signals"]["anchor_title_match"] is True


def test_expert_corpus_skips_generic_openalex_root(tmp_path: Path, monkeypatch) -> None:
    task = {
        "id": "task_generic_openalex_root",
        "task_type": "expert_corpus_backfill",
        "topic_id": "topic_expert",
        "query": "Kaiming He papers",
        "task_json": json.dumps(
            {
                "lens_id": "representation_ablation_lens",
                "source_person_id": "person_kaiming_he",
                "source_records": [
                    {
                        "id": "src_kaiming_he_papers",
                        "name": "Kaiming He Paper Watch",
                        "url": "https://openalex.org/",
                        "type": "paper_author_watch",
                    }
                ],
            }
        ),
    }
    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.fetch_url_text",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("generic index roots are discovery routes, not documents")
        ),
    )
    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.PROVIDERS",
        {name: (lambda query, *, max_results=5: []) for name in ("brave_web", "hn_algolia", "github_repos")},
    )
    db_path = init_sqlite(tmp_path / "generic-openalex.sqlite")
    with sqlite3.connect(db_path) as conn:
        results, attempts = _collect_round_results(
            task["query"], task=task, conn=conn, max_results_per_provider=2
        )

    assert results == []
    assert attempts[0]["status"] == "skipped_discovery_only_source"


def test_expert_corpus_hydrates_explicit_authoritative_homepage(
    tmp_path: Path,
    monkeypatch,
) -> None:
    task = {
        "id": "task_authoritative_homepage",
        "task_type": "expert_corpus_backfill",
        "topic_id": "topic_expert",
        "query": "Shunyu Yao agent systems",
        "task_json": json.dumps(
            {
                "lens_id": "agent_trajectory_react_lens",
                "source_person_id": "person_shunyu_yao",
                "source_records": [
                    {
                        "id": "src_shunyu_yao_homepage",
                        "name": "Shunyu Yao Homepage",
                        "url": "https://ysymyth.github.io/",
                        "type": "personal_homepage",
                        "source_role": "person_owned_profile_and_work_index",
                        "hydrate_as_document": True,
                    }
                ],
            }
        ),
    }

    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.fetch_url_text",
        lambda *_args, **_kwargs: """
        <html><body><main>
        <h1>Shunyu Yao</h1>
        <p>I am a researcher at OpenAI. I study agents.</p>
        <h2>Selected work</h2>
        <p>ReAct, Tree of Thoughts, Language Agents, and tau-bench.</p>
        <h2>Online talks</h2>
        <p>On Formulating and Evaluating Language Agents.</p>
        </main></body></html>
        """,
    )
    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.PROVIDERS",
        {
            name: (lambda query, *, max_results=5: [])
            for name in ("brave_web", "hn_algolia", "github_repos")
        },
    )
    db_path = init_sqlite(tmp_path / "authoritative-homepage.sqlite")
    with sqlite3.connect(db_path) as conn:
        results, attempts = _collect_round_results(
            task["query"], task=task, conn=conn, max_results_per_provider=2
        )

    direct = [item for item in results if item["provider"] == "direct_source_fetch"]
    assert len(direct) == 1
    assert "I study agents" in direct[0]["raw"]["body"]
    assert direct[0]["raw"]["source_record"]["hydrate_as_document"] is True
    assert attempts[0]["status"] == "pass"


def test_expert_corpus_hydrates_github_repo_from_raw_readme(tmp_path: Path, monkeypatch) -> None:
    task = {
        "id": "task_exact_github_repo",
        "task_type": "expert_corpus_backfill",
        "topic_id": "topic_expert",
        "query": "Andrej Karpathy autoresearch",
        "task_json": json.dumps(
            {
                "lens_id": "minimal_builder_systems_lens",
                "source_person_id": "person_andrej_karpathy",
                "person_identity": {
                    "canonical_name": "Andrej Karpathy",
                    "github_handles": ["karpathy"],
                },
                "source_records": [
                    {
                        "id": "src_karpathy_autoresearch",
                        "name": "Andrej Karpathy autoresearch",
                        "url": "https://github.com/karpathy/autoresearch",
                        "type": "github_repo",
                        "source_role": "person_owned_method_artifact",
                    }
                ],
            }
        ),
    }
    fetched_urls: list[str] = []

    def fake_fetch(url: str, *, timeout: float = 20.0, headers=None) -> str:
        fetched_urls.append(url)
        assert url == "https://raw.githubusercontent.com/karpathy/autoresearch/HEAD/README.md"
        return """# autoresearch

An autonomous research loop edits a training program, runs a fixed time-budget
experiment, records a validation metric, and keeps only measured improvements.
The research contract fixes the dataset, evaluator, and promotion rule so each
candidate can be compared against the same baseline.
"""

    monkeypatch.setattr("getinfo.intelligence.exploration_loop.fetch_url_text", fake_fetch)
    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.PROVIDERS",
        {name: (lambda query, *, max_results=5: []) for name in ("brave_web", "hn_algolia", "github_repos")},
    )
    db_path = init_sqlite(tmp_path / "exact-github.sqlite")
    with sqlite3.connect(db_path) as conn:
        results, attempts = _collect_round_results(
            task["query"], task=task, conn=conn, max_results_per_provider=2
        )

    direct = [item for item in results if item["provider"] == "direct_source_fetch"]
    assert fetched_urls == ["https://raw.githubusercontent.com/karpathy/autoresearch/HEAD/README.md"]
    assert len(direct) == 1
    assert "fixed time-budget" in direct[0]["raw"]["body"]
    assert direct[0]["raw"]["source_record"]["id"] == "src_karpathy_autoresearch"
    assert attempts[0]["route"] == "github_raw_readme"


def test_expert_corpus_uses_hash_verified_registered_local_capture_when_network_fails(
    tmp_path: Path,
    monkeypatch,
) -> None:
    archive_path = tmp_path / "autoresearch.tar.gz"
    readme = (
        "# autoresearch\n\n"
        "An autonomous research loop edits one bounded training program, runs a fixed "
        "time-budget experiment, compares validation bits per byte against the same "
        "baseline, records every candidate, and keeps only measured improvements.\n"
    ).encode("utf-8")
    with tarfile.open(archive_path, "w:gz") as archive:
        info = tarfile.TarInfo("autoresearch-main/README.md")
        info.size = len(readme)
        archive.addfile(info, io.BytesIO(readme))
    archive_sha256 = hashlib.sha256(archive_path.read_bytes()).hexdigest()
    task = {
        "id": "task_local_capture_fallback",
        "task_type": "expert_corpus_backfill",
        "topic_id": "topic_expert",
        "query": "Andrej Karpathy autoresearch",
        "task_json": json.dumps(
            {
                "lens_id": "minimal_builder_systems_lens",
                "source_person_id": "person_andrej_karpathy",
                "source_records": [
                    {
                        "id": "src_karpathy_autoresearch",
                        "name": "Andrej Karpathy autoresearch",
                        "url": "https://github.com/karpathy/autoresearch",
                        "type": "github_repo",
                        "local_capture_path": str(archive_path),
                        "local_capture_member": "autoresearch-main/README.md",
                        "local_capture_sha256": archive_sha256,
                    }
                ],
            }
        ),
    }
    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.fetch_url_text",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(TimeoutError("network timeout")),
    )
    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.PROVIDERS",
        {name: (lambda query, *, max_results=5: []) for name in ("brave_web", "hn_algolia", "github_repos")},
    )
    db_path = init_sqlite(tmp_path / "local-capture.sqlite")
    with sqlite3.connect(db_path) as conn:
        results, attempts = _collect_round_results(
            task["query"], task=task, conn=conn, max_results_per_provider=2
        )

    direct = [item for item in results if item["provider"] == "direct_source_fetch"]
    assert len(direct) == 1
    assert "validation bits per byte" in direct[0]["raw"]["body"]
    assert direct[0]["raw"]["local_capture"]["sha256"] == archive_sha256
    capture_attempt = next(
        item for item in attempts if item.get("route") == "registered_local_capture"
    )
    assert capture_attempt["status"] == "pass"
    assert capture_attempt["content_sha256"] == hashlib.sha256(readme).hexdigest()


def test_round_collection_executes_the_current_follow_up_query(
    tmp_path: Path, monkeypatch
) -> None:
    task = {
        "id": "task_follow_up_query",
        "task_type": "reproduction_probe",
        "topic_id": "topic_false_success",
        "query": "broad original query",
        "task_json": json.dumps(
            {
                "query": "broad original query",
                "generated_by": "research_expansion.mine",
            }
        ),
    }
    observed_queries: dict[str, list[str]] = {}

    def fake_provider(provider_name: str):
        def collect(query: str, *, max_results: int = 5) -> list[dict[str, object]]:
            observed_queries.setdefault(provider_name, []).append(query)
            return []

        return collect

    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.PROVIDERS",
        {
            name: fake_provider(name)
            for name in (
                "brave_web",
                "bing_rss",
                "hn_algolia",
                "github_repos",
                "arxiv_api",
                "openalex",
            )
        },
    )
    db_path = init_sqlite(tmp_path / "follow-up-query.sqlite")
    follow_up = (
        "site:github.com/mit-han-lab/mlsys2026-flashinfer-contest "
        "benchmark results baseline"
    )
    with sqlite3.connect(db_path) as conn:
        _collect_round_results(
            follow_up,
            task=task,
            conn=conn,
            max_results_per_provider=2,
        )

    assert observed_queries
    assert observed_queries["github_repos"] == [
        "https://github.com/mit-han-lab/mlsys2026-flashinfer-contest"
    ]
    assert observed_queries["brave_web"] == [follow_up]
    assert observed_queries["bing_rss"] == [follow_up]
    assert observed_queries["hn_algolia"] == [follow_up]


def test_intake_rejection_quarantines_scope_drift_before_persistence() -> None:
    relevant_url = "https://github.com/mit-han-lab/kernel-design-agents"
    noisy_url = "https://example.test/unrelated-adult-result"
    results = [
        {"url": relevant_url, "title": "Kernel Design Agents"},
        {"url": noisy_url, "title": "Unrelated result"},
    ]

    accepted, rejected = _apply_intake_decision(
        results,
        {
            "accepted": False,
            "accepted_result_urls": [relevant_url],
            "rejected_result_urls": [noisy_url],
            "risk_flags": ["scope_drift_or_corruption"],
        },
    )

    assert [item["url"] for item in accepted] == [relevant_url]
    assert [item["url"] for item in rejected] == [noisy_url]


def test_intake_pack_rejection_without_item_allowlist_quarantines_all() -> None:
    results = [{"url": "https://example.test/noise", "title": "Noise"}]

    accepted, rejected = _apply_intake_decision(
        results,
        {"accepted": False, "risk_flags": ["scope_drift_or_corruption"]},
    )

    assert accepted == []
    assert rejected == results


def test_bing_scope_drift_is_filtered_before_round_evidence(tmp_path: Path, monkeypatch) -> None:
    task = {
        "id": "task_bing_scope_filter",
        "task_type": "official_results_search",
        "topic_id": "topic_false_success",
        "query": "MIT HAN Lab Kernel Design Agents",
        "task_json": json.dumps({"provider_hints": ["bing_rss"]}),
    }

    def empty_provider(query: str, *, max_results: int = 5):
        return []

    def noisy_bing(query: str, *, max_results: int = 5):
        return [
            {
                "provider": "bing_rss",
                "title": "MIT HAN Lab Kernel Design Agents",
                "url": "https://github.com/mit-han-lab/kernel-design-agents",
                "summary": "Official kernel-agent workflow and benchmark repository.",
                "source_type": "web_search",
                "raw": {"query": query},
            },
            {
                "provider": "bing_rss",
                "title": "Easy weeknight recipes",
                "url": "https://example.test/food",
                "summary": "Unrelated cooking results and restaurant offers.",
                "source_type": "web_search",
                "raw": {"query": query},
            },
        ]

    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.PROVIDERS",
        {
            "bing_rss": noisy_bing,
            "brave_web": empty_provider,
            "hn_algolia": empty_provider,
            "github_repos": empty_provider,
            "arxiv_api": empty_provider,
            "openalex": empty_provider,
        },
    )
    db_path = init_sqlite(tmp_path / "bing-scope-filter.sqlite")
    with sqlite3.connect(db_path) as conn:
        results, attempts = _collect_round_results(
            task["query"],
            task=task,
            conn=conn,
            max_results_per_provider=5,
        )

    assert [item["url"] for item in results] == [
        "https://github.com/mit-han-lab/kernel-design-agents"
    ]
    bing_attempt = next(item for item in attempts if item["provider"] == "bing_rss")
    assert bing_attempt["returned_count"] == 2
    assert bing_attempt["rejected_count"] == 1


def test_paper_provider_uses_exact_arxiv_identifier_from_follow_up(
    tmp_path: Path, monkeypatch
) -> None:
    task = {
        "id": "task_exact_arxiv_follow_up",
        "task_type": "paper_lineage_search",
        "topic_id": "topic_false_success",
        "query": "FlashInfer-Bench paper lineage",
        "task_json": "{}",
    }
    observed: dict[str, list[str]] = {}

    def provider(name: str):
        def collect(query: str, *, max_results: int = 5):
            observed.setdefault(name, []).append(query)
            return []

        return collect

    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.PROVIDERS",
        {
            name: provider(name)
            for name in (
                "brave_web",
                "bing_rss",
                "hn_algolia",
                "github_repos",
                "arxiv_api",
                "openalex",
            )
        },
    )
    db_path = init_sqlite(tmp_path / "exact-arxiv-follow-up.sqlite")
    follow_up = "arXiv 2601.00227 FlashInfer-Bench references citations related work"
    with sqlite3.connect(db_path) as conn:
        _collect_round_results(
            follow_up,
            task=task,
            conn=conn,
            max_results_per_provider=2,
        )

    assert observed["arxiv_api"] == ["id:2601.00227"]
    assert observed["openalex"] == [follow_up]


def test_legacy_investigation_journal_identity_is_task_scoped_and_versioned() -> None:
    first = {
        "id": "task_same_type_a",
        "task_type": "paper_lineage_search",
        "query": "first lineage",
    }
    second = {
        "id": "task_same_type_b",
        "task_type": "paper_lineage_search",
        "query": "second lineage",
    }

    first_id = _legacy_investigation_contract_id(first)
    second_id = _legacy_investigation_contract_id(second)

    assert first_id != second_id
    assert "task_same_type_a" in first_id
    assert "v5" in first_id


def _register_verified_source(
    conn: sqlite3.Connection,
    *,
    source_id: str,
    url: str,
    source_type: str,
    aliases: tuple[tuple[str, str], ...] = (),
) -> None:
    now = utc_now()
    canonical = canonicalize_url(url)
    identity_key = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    conn.execute(
        """
        INSERT INTO source_universe_sources
          (id, identity_key, display_name, source_type, canonical_url,
           lifecycle_status, trust_ceiling, parent_entity_id, privacy_scope,
           quality_json, admission_json, refresh_policy_json, created_at,
           updated_at, raw_json)
        VALUES (?, ?, ?, ?, ?, 'active', 'fact', NULL, 'public', '{}', ?, '{}', ?, ?, ?)
        """,
        (
            source_id,
            identity_key,
            source_id,
            source_type,
            canonical,
            json.dumps(
                {
                    "identity": {
                        "verified": True,
                        "independent_evidence_count": 1,
                    }
                },
                sort_keys=True,
            ),
            now,
            now,
            json.dumps({"source_family": source_type}, sort_keys=True),
        ),
    )
    conn.execute(
        """
        INSERT INTO source_identity_evidence
          (id, source_id, evidence_type, source_url, claim_text, confidence,
           verified, independent, observed_at, raw_json)
        VALUES (?, ?, 'canonical_owner_page', ?, 'verified source identity', 0.99,
                1, 1, ?, '{}')
        """,
        (f"identity_{source_id}", source_id, canonical, now),
    )
    for alias_id, alias_url in aliases:
        conn.execute(
            """
            INSERT INTO source_identity_aliases_v2
              (alias_source_id, canonical_source_id, identity_key, reason,
               created_at, updated_at, raw_json)
            VALUES (?, ?, ?, 'fixture alias', ?, ?, ?)
            """,
            (
                alias_id,
                source_id,
                identity_key,
                now,
                now,
                json.dumps({"canonical_url": alias_url}, sort_keys=True),
            ),
        )
    conn.commit()


def test_single_seed_and_all_ai_503_fails_closed_in_legacy_adapter(
    tmp_path: Path, monkeypatch
) -> None:
    def unavailable_provider(query: str, *, max_results: int = 5):
        raise RuntimeError("HTTP 503 provider unavailable")

    def unavailable_ai(**kwargs):
        fallback = dict(kwargs.get("fallback") or {})
        return {
            **fallback,
            "_ai": {
                "status": "fallback",
                "provider": "fixture",
                "model": "fixture-high",
                "error": "HTTP 503 model unavailable",
            },
        }

    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.PROVIDERS",
        {
            name: unavailable_provider
            for name in ("brave_web", "hn_algolia", "github_repos", "arxiv_api", "openalex")
        },
    )
    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.run_ai_json_agent", unavailable_ai
    )

    with _database(tmp_path) as conn:
        result = run_exploration_loop(
            conn,
            run_id="single_seed_all_ai_503",
            artifact_dir=tmp_path,
            limit=1,
            max_rounds=2,
            max_results_per_provider=1,
            ai_mode="mock",
            require_queued=True,
        )
        task = conn.execute(
            "SELECT status FROM exploration_tasks WHERE id='task_false_success'"
        ).fetchone()
        run = conn.execute(
            "SELECT status, raw_json FROM exploration_runs WHERE task_id='task_false_success'"
        ).fetchone()
        synthesis_count = conn.execute(
            "SELECT COUNT(*) FROM normalized_events WHERE canonical_url LIKE 'getinfo://exploration-synthesis/%'"
        ).fetchone()[0]

    assert result["status"] == "blocked"
    assert result["completed"] == 0
    assert result["blocked"] == 1
    assert result["validated_receipt_count"] == 0
    assert task["status"] == "blocked"
    assert run["status"] == "blocked"
    raw = json.loads(run["raw_json"])
    assert raw["investigation_receipt"]["status"] == "blocked_model_unavailable"
    assert raw["investigation_receipt"]["completed_task_count"] == 0
    assert synthesis_count == 0


def test_legacy_adapter_completes_only_with_gain_and_grounded_ai_receipts(
    tmp_path: Path, monkeypatch
) -> None:
    evidence_url = "https://lab.example.org/research/new-result"

    def provider(query: str, *, max_results: int = 5):
        return [
            {
                "provider": "official",
                "title": "New official result",
                "url": evidence_url,
                "summary": "A newly retrieved result with method and benchmark details.",
                "source_type": "official_research_blog",
                "raw": {"query": query},
                "score_hint": 0.9,
            }
        ]

    def successful_ai(**kwargs):
        if kwargs["agent_id"] == "exploration_critic":
            return {
                "gaps": [],
                "follow_up_queries": [],
                "converged": True,
                "reason": "The compatibility-tier contract has new grounded evidence.",
                "risk_flags": [],
                "_ai": {"status": "pass", "provider": "fixture", "model": "fixture-high"},
            }
        return {
            "title": "Grounded synthesis",
            "summary": "The official result supports a bounded research claim.",
            "hypotheses": [
                {
                    "title": "The retrieved method is suitable for a bounded reproduction.",
                    "layer": "inference",
                    "evidence_urls": [evidence_url],
                    "confidence": 0.7,
                }
            ],
            "contradictions": [],
            "next_exploration_tasks": [],
            "_ai": {"status": "pass", "provider": "fixture", "model": "fixture-high"},
        }

    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.PROVIDERS",
        {name: provider for name in ("brave_web", "hn_algolia", "github_repos", "arxiv_api", "openalex")},
    )
    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.run_ai_json_agent", successful_ai
    )

    with _database(tmp_path) as conn:
        conn.execute(
            "UPDATE exploration_tasks SET task_type='lab_strategy_backfill', task_json='{}' WHERE id='task_false_success'"
        )
        _register_verified_source(
            conn,
            source_id="source_verified_lab",
            url=evidence_url,
            source_type="official_research_blog",
        )
        conn.commit()
        result = run_exploration_loop(
            conn,
            run_id="grounded_gain_success",
            artifact_dir=tmp_path,
            limit=1,
            max_rounds=2,
            max_results_per_provider=1,
            ai_mode="mock",
            require_queued=True,
        )
        run = conn.execute(
            "SELECT status, raw_json FROM exploration_runs WHERE task_id='task_false_success'"
        ).fetchone()

    assert result["status"] == "pass"
    assert result["completed"] == 1
    assert result["validated_receipt_count"] == 1
    raw = json.loads(run["raw_json"])
    receipt = raw["investigation_receipt"]
    assert receipt["status"] == "completed_validated"
    assert receipt["cumulative_evidence_gain"]["scalar"] > 0
    assert receipt["critic_receipt"]["status"] == "completed"
    assert receipt["synthesis_receipt"]["status"] == "completed"


def test_legacy_adapter_resume_counts_only_reverified_prior_completion(
    tmp_path: Path, monkeypatch
) -> None:
    evidence_url = "https://lab.example.org/research/resumable-result"

    def provider(query: str, *, max_results: int = 5):
        return [
            {
                "provider": "official",
                "title": "Resumable official result",
                "url": evidence_url,
                "summary": "A grounded result with method and benchmark details.",
                "source_type": "official_research_blog",
                "raw": {"query": query},
                "score_hint": 0.9,
            }
        ]

    def successful_ai(**kwargs):
        if kwargs["agent_id"] == "exploration_critic":
            return {
                "gaps": [],
                "follow_up_queries": [],
                "converged": True,
                "reason": "The prior task has grounded evidence.",
                "risk_flags": [],
                "_ai": {"status": "pass", "provider": "fixture", "model": "fixture-high"},
            }
        return {
            "title": "Grounded resumable synthesis",
            "summary": "The official result supports one bounded claim.",
            "hypotheses": [
                {
                    "title": "The result supports a bounded reproduction.",
                    "layer": "inference",
                    "evidence_urls": [evidence_url],
                    "confidence": 0.7,
                }
            ],
            "contradictions": [],
            "next_exploration_tasks": [],
            "_ai": {"status": "pass", "provider": "fixture", "model": "fixture-high"},
        }

    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.PROVIDERS",
        {name: provider for name in ("brave_web", "hn_algolia", "github_repos", "arxiv_api", "openalex")},
    )
    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.run_ai_json_agent", successful_ai
    )

    with _database(tmp_path) as conn:
        conn.execute(
            "UPDATE exploration_tasks SET task_type='lab_strategy_backfill', task_json='{}' "
            "WHERE id='task_false_success'"
        )
        _register_verified_source(
            conn,
            source_id="source_verified_resume",
            url=evidence_url,
            source_type="official_research_blog",
        )
        conn.commit()
        first = run_exploration_loop(
            conn,
            run_id="resumable_grounded_run",
            artifact_dir=tmp_path,
            limit=1,
            max_rounds=2,
            max_results_per_provider=1,
            ai_mode="mock",
            require_queued=True,
        )
        now = utc_now()
        conn.execute(
            """
            INSERT INTO exploration_tasks
              (id, topic_id, parent_hypothesis_id, task_type, status, priority,
               privacy_scope, query, rationale, task_json, created_at, updated_at)
            VALUES ('task_private_resume', 'topic_false_success', NULL,
                    'private_profile_probe', 'queued', 'p0', 'private_local',
                    'Inspect a private profile', 'Must remain local', '{}', ?, ?)
            """,
            (now, now),
        )
        conn.commit()
        resumed = run_exploration_loop(
            conn,
            run_id="resumable_grounded_run",
            artifact_dir=tmp_path,
            limit=1,
            max_rounds=2,
            max_results_per_provider=1,
            ai_mode="mock",
            require_queued=True,
            execute_private=False,
        )

    assert first["completed"] == 1
    assert resumed["status"] == "partial"
    assert resumed["completed"] == 1
    assert resumed["validated_receipt_count"] == 1
    assert resumed["recovered_validated_receipt_count"] == 1
    assert resumed["inserted_event_count"] == 1
    assert resumed["blocked"] == 1


def test_legacy_adapter_accepts_only_scoped_grounded_negative_completion(
    tmp_path: Path,
    monkeypatch,
) -> None:
    urls = (
        "https://lab.example.org/results",
        "https://arxiv.org/abs/2606.12345",
        "https://github.com/lab/repo/releases",
    )
    families = ("official_blog", "paper_index", "code_repository")

    def provider(query: str, *, max_results: int = 5):
        return [
            {
                "provider": "fixture",
                "title": f"Checked source {index}",
                "url": url,
                "summary": "The captured source contains no published ablation result.",
                "source_type": family,
                "raw": {"query": query},
                "score_hint": 0.9,
            }
            for index, (url, family) in enumerate(zip(urls, families), 1)
        ]

    bounded_finding = {
        "statement": "No ablation result was found in the three checked sources.",
        "bounded_scope": "the captured official page, paper record, and repository releases",
        "checked_source_urls": list(urls),
        "evidence_urls": list(urls),
        "bounded_gap_ids": ["missing_official_ablation_results"],
        "exhaustive_within_scope": True,
        "confidence": 0.8,
    }

    def ai(**kwargs):
        if kwargs["agent_id"] == "exploration_evidence_intake":
            return {
                "accepted": True,
                "risk_flags": [],
                "_ai": {"status": "pass", "provider": "fixture", "model": "fixture"},
            }
        if kwargs["agent_id"] == "exploration_critic":
            return {
                "gaps": ["missing_official_ablation_results"],
                "follow_up_queries": [],
                "contradictions": [],
                "bounded_negative_findings": [bounded_finding],
                "converged": True,
                "reason": "The absence claim is bounded to three verified captured sources.",
                "risk_flags": [],
                "_ai": {"status": "pass", "provider": "fixture", "model": "fixture"},
            }
        return {
            "title": "Bounded negative synthesis",
            "summary": "No ablation result was found within the explicitly checked sources.",
            "hypotheses": [],
            "contradictions": [],
            "bounded_negative_findings": [bounded_finding],
            "next_exploration_tasks": [],
            "_ai": {"status": "pass", "provider": "fixture", "model": "fixture"},
        }

    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.PROVIDERS",
        {
            name: provider
            for name in (
                "brave_web",
                "bing_rss",
                "hn_algolia",
                "github_repos",
                "arxiv_api",
                "openalex",
            )
        },
    )
    monkeypatch.setattr("getinfo.intelligence.exploration_loop.run_ai_json_agent", ai)

    with _database(tmp_path) as conn:
        for index, (url, family) in enumerate(zip(urls, families), 1):
            _register_verified_source(
                conn,
                source_id=f"source_bounded_{index}",
                url=url,
                source_type=family,
            )
        conn.execute(
            "UPDATE exploration_tasks SET task_type='official_results_search', "
            "query='Check official ablation results', task_json=? "
            "WHERE id='task_false_success'",
            (json.dumps({"minimum_independent_sources": 3}),),
        )
        conn.commit()
        result = run_exploration_loop(
            conn,
            run_id="bounded_negative_success",
            artifact_dir=tmp_path,
            limit=1,
            max_rounds=1,
            max_results_per_provider=3,
            ai_mode="mock",
            require_queued=True,
        )

    receipt = result["investigation_receipts"][0]
    bounded_claims = [
        claim
        for claim in receipt["final_evidence"]["claims"]
        if claim["claim_type"] == "bounded_negative_finding"
    ]
    assert result["completed"] == 1
    assert result["validated_receipt_count"] == 1
    assert receipt["status"] == "completed_with_gaps"
    assert receipt["unresolved_gaps"] == ["missing_official_ablation_results"]
    assert bounded_claims
    assert bounded_claims[0]["exhaustive_within_scope"] is True


def test_unregistered_distinct_urls_remain_candidates_and_cannot_complete(
    tmp_path: Path, monkeypatch
) -> None:
    def provider(query: str, *, max_results: int = 5):
        return [
            {
                "provider": "web_search",
                "title": f"Unverified result {index}",
                "url": f"https://unverified-{index}.example.org/result",
                "summary": "A distinct URL without verified source identity metadata.",
                "source_type": family,
                "raw": {"query": query},
                "score_hint": 0.8,
            }
            for index, family in enumerate(
                ("official_research_blog", "paper_index", "code_repository"), 1
            )
        ]

    def successful_ai(**kwargs):
        if kwargs["agent_id"] == "exploration_critic":
            return {
                "gaps": [],
                "follow_up_queries": [],
                "contradictions": [],
                "converged": True,
                "reason": "URLs exist but identity remains unverified.",
                "risk_flags": [],
                "_ai": {"status": "pass", "provider": "fixture", "model": "fixture-high"},
            }
        if kwargs["agent_id"] == "exploration_evidence_intake":
            return {
                "accepted": True,
                "risk_flags": [],
                "_ai": {"status": "pass", "provider": "fixture", "model": "fixture-high"},
            }
        raise AssertionError("synthesis must not run for unverified sources")

    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.PROVIDERS",
        {name: provider for name in ("brave_web", "hn_algolia", "github_repos", "arxiv_api", "openalex")},
    )
    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.run_ai_json_agent", successful_ai
    )

    with _database(tmp_path) as conn:
        conn.execute(
            "UPDATE exploration_tasks SET task_type='lab_strategy_backfill', task_json=? WHERE id='task_false_success'",
            (json.dumps({"minimum_independent_sources": 3}),),
        )
        conn.commit()
        result = run_exploration_loop(
            conn,
            run_id="unverified_urls",
            artifact_dir=tmp_path,
            limit=1,
            max_rounds=1,
            max_results_per_provider=3,
            ai_mode="mock",
            require_queued=True,
        )

    receipt = result["investigation_receipts"][0]
    assert result["completed"] == 0
    assert result["blocked"] == 1
    assert receipt["independent_source_count"] == 0
    assert receipt["verified_source_family_count"] == 0


def test_registry_aliases_collapse_to_one_verified_independence_group(
    tmp_path: Path,
) -> None:
    with _database(tmp_path) as conn:
        alias_url = "https://mirror.example.net/lab-result"
        canonical_url = "https://lab.example.org/research/result"
        _register_verified_source(
            conn,
            source_id="source_lab_result",
            url=canonical_url,
            source_type="official_research_blog",
            aliases=(("source_lab_result_mirror", alias_url),),
        )
        task = dict(
            conn.execute(
                "SELECT * FROM exploration_tasks WHERE id='task_false_success'"
            ).fetchone()
        )
        backend = _LegacyGovernedInvestigationBackend(
            conn=conn,
            run_id="alias_resolution",
            task=task,
            task_budget={
                "max_results_per_provider": 2,
                "min_distinct_sources": 1,
                "min_rounds_before_convergence": 0,
                "max_rounds": 1,
                "max_follow_up_queries": 1,
            },
            artifact_dir=tmp_path,
            ai_mode="mock",
        )
        canonical = backend.identity_resolver.resolve(
            {
                "provider": "official",
                "url": canonical_url,
                "source_type": "official_research_blog",
                "title": "Canonical",
                "summary": "Canonical source",
                "raw": {},
            },
            privacy_scope="public",
        )
        alias = backend.identity_resolver.resolve(
            {
                "provider": "mirror",
                "url": alias_url,
                "source_type": "mirror",
                "title": "Mirror",
                "summary": "Mirrored source",
                "raw": {},
            },
            privacy_scope="public",
        )

    assert canonical.source_id == alias.source_id == "source_lab_result"
    assert canonical.independence_group == alias.independence_group
    assert canonical.counts_as_independent is True
    assert alias.counts_as_independent is True


def test_new_backend_process_reuses_gateway_cache_and_persisted_tool_results(
    tmp_path: Path, monkeypatch
) -> None:
    provider_calls = 0
    ai_calls = 0

    def provider(query: str, *, max_results: int = 5):
        nonlocal provider_calls
        provider_calls += 1
        return [
            {
                "provider": "official",
                "title": "Recovered official evidence",
                "url": "https://lab.example.org/recovered-result",
                "summary": "Evidence persisted before the simulated process restart.",
                "source_type": "official_research_blog",
                "raw": {"query": query},
                "score_hint": 0.9,
            }
        ]

    def successful_critic(**kwargs):
        nonlocal ai_calls
        ai_calls += 1
        return {
            "gaps": [],
            "follow_up_queries": [],
            "converged": True,
            "reason": "Recovered governed critic result.",
            "risk_flags": [],
            "_ai": {"status": "pass", "provider": "fixture", "model": "fixture-high"},
        }

    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.PROVIDERS",
        {name: provider for name in ("brave_web", "hn_algolia", "github_repos", "arxiv_api", "openalex")},
    )
    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.run_ai_json_agent", successful_critic
    )

    with _database(tmp_path) as conn:
        _register_verified_source(
            conn,
            source_id="source_recovered_lab",
            url="https://lab.example.org/recovered-result",
            source_type="official_research_blog",
        )
        task = dict(
            conn.execute(
                "SELECT * FROM exploration_tasks WHERE id='task_false_success'"
            ).fetchone()
        )
        task["_artifact_dir"] = str(tmp_path)
        seeds = _task_seed_results(task)
        initial = EvidenceSet(
            sources=(
                _task_scope_identity(task),
                *(_legacy_result_identity(item, privacy_scope="public") for item in seeds),
            ),
            claims=(),
            contradictions=(),
            critical_gaps=("missing_independent_source",),
            blackboard_anchor="bb_restart",
            context_anchor="ctx_restart",
        )
        contract = InvestigationContract(
            contract_id="restart_contract",
            dossier_id="restart_dossier",
            objective="Verify restart idempotency.",
            initial_questions=("Find an independent result.",),
            minimum_independent_sources=1,
            max_rounds_budget=1,
        )
        plan = QuestionPlanner().plan(
            contract_id=contract.contract_id,
            dossier_id=contract.dossier_id,
            round_index=0,
            evidence=initial,
            initial_questions=contract.initial_questions,
        )
        budget = {
            "max_results_per_provider": 1,
            "min_distinct_sources": 1,
            "min_rounds_before_convergence": 0,
            "max_rounds": 1,
            "max_follow_up_queries": 2,
        }
        first = _LegacyGovernedInvestigationBackend(
            conn=conn,
            run_id="restart_run",
            task=task,
            task_budget=budget,
            artifact_dir=tmp_path,
            ai_mode="mock",
        ).investigate_round(
            round_id="round_restart",
            dossier_id=contract.dossier_id,
            contract=contract,
            plan=plan,
            evidence=initial,
            remaining_wall_seconds=60,
            remaining_cost_usd=1,
        )
        provider_calls_after_first = provider_calls

        second = _LegacyGovernedInvestigationBackend(
            conn=conn,
            run_id="restart_run",
            task=task,
            task_budget=budget,
            artifact_dir=tmp_path,
            ai_mode="mock",
        ).investigate_round(
            round_id="round_restart",
            dossier_id=contract.dossier_id,
            contract=contract,
            plan=plan,
            evidence=initial,
            remaining_wall_seconds=60,
            remaining_cost_usd=1,
        )

    assert first.status == "completed"
    assert second.status == "completed"
    assert provider_calls_after_first > 0
    assert provider_calls == provider_calls_after_first
    # The governed round has two independently cached model stages: evidence
    # intake first, then a critic over the canonical signed evidence context.
    assert ai_calls == 2
    assert second.evidence.independent_source_count == first.evidence.independent_source_count


def test_critic_receipt_is_bound_to_context_containing_new_evidence(
    tmp_path: Path, monkeypatch
) -> None:
    evidence_url = "https://lab.example.org/context-bound-result"
    critic_packs: list[dict[str, object]] = []

    def provider(query: str, *, max_results: int = 5):
        return [
            {
                "provider": "official",
                "title": "Context-bound result",
                "url": evidence_url,
                "summary": "New evidence must be signed before semantic critique.",
                "source_type": "official_research_blog",
                "raw": {"query": query},
                "score_hint": 0.9,
            }
        ]

    def ai(**kwargs):
        if kwargs["agent_id"] == "exploration_evidence_intake":
            return {
                "accepted": True,
                "risk_flags": [],
                "_ai": {"status": "pass", "provider": "fixture", "model": "fixture-high"},
            }
        if kwargs["agent_id"] == "exploration_critic":
            critic_packs.append(kwargs["evidence_pack"])
            return {
                "gaps": [],
                "follow_up_queries": [],
                "contradictions": [],
                "converged": True,
                "reason": "Context is complete.",
                "risk_flags": [],
                "_ai": {"status": "pass", "provider": "fixture", "model": "fixture-high"},
            }
        return {
            "title": "Synthesis",
            "summary": "Grounded.",
            "hypotheses": [
                {"title": "Bounded claim", "evidence_urls": [evidence_url], "confidence": 0.7}
            ],
            "contradictions": [],
            "next_exploration_tasks": [],
            "_ai": {"status": "pass", "provider": "fixture", "model": "fixture-high"},
        }

    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.PROVIDERS",
        {name: provider for name in ("brave_web", "hn_algolia", "github_repos", "arxiv_api", "openalex")},
    )
    monkeypatch.setattr("getinfo.intelligence.exploration_loop.run_ai_json_agent", ai)

    with _database(tmp_path) as conn:
        _register_verified_source(
            conn,
            source_id="source_context_bound",
            url=evidence_url,
            source_type="official_research_blog",
        )
        conn.execute(
            "UPDATE exploration_tasks SET task_type='lab_strategy_backfill', task_json='{}' WHERE id='task_false_success'"
        )
        conn.commit()
        result = run_exploration_loop(
            conn,
            run_id="context_bound",
            artifact_dir=tmp_path,
            limit=1,
            max_rounds=1,
            max_results_per_provider=1,
            ai_mode="mock",
            require_queued=True,
        )

    receipt = result["investigation_receipts"][0]
    round_receipt = receipt["round_receipts"][0]
    signed_evidence_ids = sorted(
        evidence_id
        for source in round_receipt["evidence_after"]["sources"]
        for evidence_id in source["evidence_ids"]
    )
    assert critic_packs
    assert any(item["url"] == evidence_url for item in critic_packs[0]["evidence"])
    assert round_receipt["critic_receipt"]["evidence_ids"] == signed_evidence_ids
    assert round_receipt["critic_receipt"]["context_receipt_sha256"] == round_receipt["evidence_after"]["context_anchor"]


def test_critic_contradiction_becomes_typed_and_blocks_validation(
    tmp_path: Path, monkeypatch
) -> None:
    urls = (
        "https://lab.example.org/result",
        "https://arxiv.org/abs/2606.12345",
        "https://github.com/lab/result",
    )

    def provider(query: str, *, max_results: int = 5):
        return [
            {
                "provider": "fixture",
                "title": f"Evidence {index}",
                "url": url,
                "summary": "Grounded evidence.",
                "source_type": family,
                "raw": {"query": query},
                "score_hint": 0.9,
            }
            for index, (url, family) in enumerate(
                zip(urls, ("official_blog", "paper_index", "code_repository")), 1
            )
        ]

    def ai(**kwargs):
        if kwargs["agent_id"] == "exploration_evidence_intake":
            return {"accepted": True, "_ai": {"status": "pass", "provider": "fixture", "model": "fixture"}}
        if kwargs["agent_id"] == "exploration_critic":
            return {
                "gaps": [],
                "follow_up_queries": [],
                "contradictions": [
                    {
                        "claim": "The benchmark gain is robust.",
                        "counterpoint": "The repository uses a different baseline.",
                        "severity": "high",
                        "evidence_urls": [urls[1], urls[2]],
                    }
                ],
                "converged": True,
                "reason": "A material contradiction remains.",
                "risk_flags": ["baseline_mismatch"],
                "_ai": {"status": "pass", "provider": "fixture", "model": "fixture"},
            }
        raise AssertionError("synthesis must not run while contradiction is open")

    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.PROVIDERS",
        {name: provider for name in ("brave_web", "hn_algolia", "github_repos", "arxiv_api", "openalex")},
    )
    monkeypatch.setattr("getinfo.intelligence.exploration_loop.run_ai_json_agent", ai)

    with _database(tmp_path) as conn:
        for index, (url, family) in enumerate(
            zip(urls, ("official_blog", "paper_index", "code_repository")), 1
        ):
            _register_verified_source(
                conn,
                source_id=f"source_contradiction_{index}",
                url=url,
                source_type=family,
            )
        conn.execute(
            "UPDATE exploration_tasks SET task_type='lab_strategy_backfill', task_json=? WHERE id='task_false_success'",
            (json.dumps({"minimum_independent_sources": 3}),),
        )
        conn.commit()
        result = run_exploration_loop(
            conn,
            run_id="typed_contradiction",
            artifact_dir=tmp_path,
            limit=1,
            max_rounds=1,
            max_results_per_provider=3,
            ai_mode="mock",
            require_queued=True,
        )

    receipt = result["investigation_receipts"][0]
    contradiction = receipt["final_evidence"]["contradictions"][0]
    assert result["completed"] == 0
    assert contradiction["severity"] == "high"
    assert contradiction["resolved"] is False
    assert any(item.startswith("contradiction:") for item in receipt["unresolved_gaps"])
    assert any("Resolve or bound the contradiction" in question for question in receipt["round_receipts"][0]["next_questions"])


def test_model_evidence_ids_preserve_typed_contradictions_and_claim_gaps() -> None:
    supporting = _legacy_result_identity(
        {
            "provider": "fixture",
            "url": "https://lab.example.org/result",
            "source_type": "official_blog",
            "raw": {
                "identity_verification": {
                    "authority": "operator_verified",
                    "verified": True,
                    "source_family_verified": True,
                }
            },
        },
        privacy_scope="public",
    )
    counter = _legacy_result_identity(
        {
            "provider": "fixture",
            "url": "https://arxiv.org/abs/2606.12345",
            "source_type": "paper_index",
            "raw": {
                "identity_verification": {
                    "authority": "operator_verified",
                    "verified": True,
                    "source_family_verified": True,
                }
            },
        },
        privacy_scope="public",
    )
    evidence = EvidenceSet(
        sources=(supporting, counter),
        claims=(),
        contradictions=(),
        critical_gaps=(),
        blackboard_anchor="bb_typed_payload",
        context_anchor=hashlib.sha256(
            "\0".join(sorted((*supporting.evidence_ids, *counter.evidence_ids))).encode(
                "utf-8"
            )
        ).hexdigest(),
    )

    contradictions, gaps = (
        _LegacyGovernedInvestigationBackend._contradictions_from_payload(
            {
                "contradictions": [
                    {
                        "claim": "The gain is robust.",
                        "counterpoint": "The replication rejects the baseline.",
                        "severity": "high",
                        "evidence_ids": [
                            supporting.evidence_ids[0],
                            counter.evidence_ids[0],
                        ],
                    }
                ]
            },
            evidence,
        )
    )
    claims = _LegacyGovernedInvestigationBackend._claims_from_synthesis(
        {
            "hypotheses": [
                {
                    "title": "The bounded deployment claim remains contested.",
                    "supporting_evidence_ids": [supporting.evidence_ids[0]],
                    "contradicting_evidence_ids": [counter.evidence_ids[0]],
                    "unresolved_gaps": ["missing_external_replication"],
                    "confidence": 0.6,
                }
            ]
        },
        evidence,
    )

    assert gaps == ()
    assert contradictions[0].evidence_ids == tuple(
        sorted((supporting.evidence_ids[0], counter.evidence_ids[0]))
    )
    assert claims[0].contradicting_evidence_ids == (counter.evidence_ids[0],)
    assert claims[0].unresolved_gaps == ("missing_external_replication",)


def test_bounded_negative_payload_becomes_grounded_typed_claim() -> None:
    official = _legacy_result_identity(
        {
            "provider": "fixture",
            "url": "https://lab.example.org/results",
            "source_type": "official_blog",
            "raw": {
                "identity_verification": {
                    "authority": "operator_verified",
                    "verified": True,
                    "source_family_verified": True,
                }
            },
        },
        privacy_scope="public",
    )
    code = _legacy_result_identity(
        {
            "provider": "fixture",
            "url": "https://github.com/lab/repo/releases",
            "source_type": "code_repository",
            "raw": {
                "identity_verification": {
                    "authority": "operator_verified",
                    "verified": True,
                    "source_family_verified": True,
                }
            },
        },
        privacy_scope="public",
    )
    evidence = EvidenceSet(
        sources=(official, code),
        claims=(),
        contradictions=(),
        critical_gaps=("missing_official_results",),
        blackboard_anchor="bb_bounded_payload",
        context_anchor=hashlib.sha256(
            "\0".join(sorted((*official.evidence_ids, *code.evidence_ids))).encode(
                "utf-8"
            )
        ).hexdigest(),
    )

    claims = _LegacyGovernedInvestigationBackend._claims_from_synthesis(
        {
            "bounded_negative_findings": [
                {
                    "statement": "No official result was found in the two checked sources.",
                    "bounded_scope": "the captured official result page and release history",
                    "checked_source_urls": [
                        "https://lab.example.org/results",
                        "https://github.com/lab/repo/releases",
                    ],
                    "evidence_urls": [
                        "https://lab.example.org/results",
                        "https://github.com/lab/repo/releases",
                    ],
                    "bounded_gap_ids": ["missing_official_results"],
                    "exhaustive_within_scope": True,
                    "confidence": 0.8,
                }
            ]
        },
        evidence,
    )

    assert len(claims) == 1
    assert claims[0].claim_type == "bounded_negative_finding"
    assert claims[0].bounded_gap_ids == ("missing_official_results",)
    assert claims[0].exhaustive_within_scope is True
    assert set(claims[0].supporting_evidence_ids) == set(evidence.evidence_ids)


def test_private_parent_cannot_materialize_public_child(tmp_path: Path) -> None:
    with _database(tmp_path) as conn:
        parent = dict(
            conn.execute(
                "SELECT * FROM exploration_tasks WHERE id='task_false_success'"
            ).fetchone()
        )
        parent["privacy_scope"] = "private_personalized"
        created = _persist_generated_exploration_tasks(
            conn,
            parent_task=parent,
            tasks=[
                {
                    "task_type": "paper_lineage_search",
                    "query": "Search a public child from private evidence",
                    "rationale": "This scope downgrade must be rejected.",
                    "privacy_scope": "public",
                }
            ],
            synthesis_normalized_event_id=None,
            dossier_id="dossier_private",
            parent_evidence_ids=("ev_private",),
        )
        child = conn.execute(
            "SELECT id FROM exploration_tasks WHERE query='Search a public child from private evidence'"
        ).fetchone()

    assert created == 0
    assert child is None


def test_child_upsert_keeps_the_more_restrictive_privacy_scope(tmp_path: Path) -> None:
    with _database(tmp_path) as conn:
        parent = dict(
            conn.execute(
                "SELECT * FROM exploration_tasks WHERE id='task_false_success'"
            ).fetchone()
        )
        parent["privacy_scope"] = "private_personalized"
        task = {
            "task_type": "paper_lineage_search",
            "query": "Bounded private lineage search",
            "rationale": "Preserve the parent's privacy boundary.",
            "privacy_scope": "private_personalized",
        }
        first = _persist_generated_exploration_tasks(
            conn,
            parent_task=parent,
            tasks=[task],
            synthesis_normalized_event_id=None,
            dossier_id="dossier_private",
            parent_evidence_ids=("ev_private",),
        )
        parent["privacy_scope"] = "restricted"
        second = _persist_generated_exploration_tasks(
            conn,
            parent_task=parent,
            tasks=[{**task, "privacy_scope": "restricted"}],
            synthesis_normalized_event_id=None,
            dossier_id="dossier_private",
            parent_evidence_ids=("ev_private",),
        )
        row = conn.execute(
            """
            SELECT status, privacy_scope
            FROM exploration_tasks
            WHERE task_type='paper_lineage_search'
              AND query='Bounded private lineage search'
            """
        ).fetchone()

    assert first == 1
    assert second == 1
    assert row["status"] == "candidate"
    assert row["privacy_scope"] == "restricted"


def test_wall_budget_exhaustion_defers_unrun_rows_and_outer_status(
    tmp_path: Path, monkeypatch
) -> None:
    ticks = iter((0.0, 2.0, 2.0, 2.0, 2.0, 2.0))
    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.time.monotonic", lambda: next(ticks, 2.0)
    )
    with _database(tmp_path) as conn:
        result = run_exploration_loop(
            conn,
            run_id="wall_deferred",
            artifact_dir=tmp_path,
            limit=1,
            max_wall_seconds=1,
            require_queued=True,
        )

    assert result["status"] == "deferred"
    assert result["completed"] == 0
    assert result["blocked"] == 0
    assert result["deferred"] == 1
    assert result["deferred_due_to_wall_time"] == 1
