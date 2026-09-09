from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

from getinfo.intelligence.exploration_scheduler import schedule_exploration_backlog
from getinfo.reporting.family import (
    AnalysisArtifact,
    SignalRecord,
    _load_analysis_artifacts,
    _load_findings,
    _load_forecasts,
    _load_promoted_signal_records,
    _load_topic_timeline,
    _record_dossier_evidence_lines,
    _recent_signal_block,
    _render_html_wrapper,
    _source_interaction_lines,
    _source_index,
    _topic_research_digest_block,
    build_report_family,
)
from getinfo.storage.sqlite_capsule import init_sqlite


def test_report_findings_and_forecasts_are_strictly_analysis_batch_scoped(
    tmp_path: Path,
) -> None:
    db = tmp_path / "run.sqlite"
    init_sqlite(db)
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute(
            """
            INSERT INTO research_topics
              (id, title, status, priority, raw_json, created_at, updated_at)
            VALUES ('topic_scope', 'Scoped topic', 'active', 'p0', '{}', 'now', 'now')
            """
        )
        conn.executemany(
            """
            INSERT INTO analysis_runs
              (id, run_id, contract_id, status, selected_topics_json,
               started_at, finished_at, raw_json)
            VALUES (?, 'scope_run', 'daily-heavy-intelligence', 'completed',
                    '["topic_scope"]', ?, ?, ?)
            """,
            (
                (
                    "analysis_pre_scope",
                    "2026-08-01T00:00:00Z",
                    "2026-08-01T00:01:00Z",
                    '{"analysis_phase":"pre_experiment"}',
                ),
                (
                    "analysis_post_scope",
                    "2026-08-01T00:02:00Z",
                    "2026-08-01T00:03:00Z",
                    '{"analysis_phase":"post_experiment"}',
                ),
            ),
        )
        conn.executemany(
            """
            INSERT INTO analysis_findings
              (id, analysis_run_id, topic_id, finding_type, title, body,
               confidence, source_event_ids_json, raw_json, created_at)
            VALUES (?, ?, 'topic_scope', 'mechanism', ?, ?, 0.9, '[]', '{}', ?)
            """,
            (
                (
                    "finding_pre",
                    "analysis_pre_scope",
                    "PRE FINDING",
                    "Historical pre content",
                    "2026-08-01T00:01:00Z",
                ),
                (
                    "finding_post",
                    "analysis_post_scope",
                    "POST FINDING",
                    "Current post content",
                    "2026-08-01T00:03:00Z",
                ),
            ),
        )
        conn.executemany(
            """
            INSERT INTO forecast_items
              (id, analysis_run_id, topic_id, title, forecast_text,
               trigger_conditions_json, horizon, confidence, status, raw_json,
               created_at, updated_at)
            VALUES (?, ?, 'topic_scope', ?, ?, '["trigger"]', '30d', 0.8,
                    'watching', '{}', ?, ?)
            """,
            (
                (
                    "forecast_pre",
                    "analysis_pre_scope",
                    "PRE FORECAST",
                    "Historical pre forecast",
                    "2026-08-01T00:01:00Z",
                    "2026-08-01T00:01:00Z",
                ),
                (
                    "forecast_post",
                    "analysis_post_scope",
                    "POST FORECAST",
                    "Current post forecast",
                    "2026-08-01T00:03:00Z",
                    "2026-08-01T00:03:00Z",
                ),
                (
                    "forecast_global",
                    None,
                    "GLOBAL FORECAST",
                    "Unbound global forecast",
                    "2026-08-01T00:04:00Z",
                    "2026-08-01T00:04:00Z",
                ),
            ),
        )
        conn.commit()

        findings = _load_findings(
            conn,
            run_id="scope_run",
            analysis_run_id="analysis_post_scope",
        )
        forecasts = _load_forecasts(
            conn,
            run_id="scope_run",
            analysis_run_id="analysis_post_scope",
        )

    assert [item.title for item in findings] == ["POST FINDING"]
    assert [item.title for item in forecasts] == ["POST FORECAST"]


def test_report_html_wrapper_renders_a_standalone_research_reader() -> None:
    markdown = """---
title: Research Brief
date: 2026-07-31
tags:
  - intelligence/daily
---
# Research Brief

> A compact judgment grounded in source documents.

## Core Judgment

Use `ratio_i` to compare the [official source](https://example.com/source).

- Evidence first
- Experiment next

| Metric | Result |
| --- | --- |
| Accuracy | 0.92 |

```python
print("verified")
```
"""

    rendered = _render_html_wrapper("research_brief", "Research Brief", markdown)

    assert '<main class="research-reader" data-product="research_brief">' in rendered
    assert '<nav class="reader-toc"' in rendered
    assert '<div class="reader-meta">' in rendered
    assert "2026-07-31" in rendered
    assert "intelligence/daily" in rendered
    assert "title: Research Brief" not in rendered
    assert 'href="#core-judgment"' in rendered
    assert '<h1 id="research-brief">Research Brief</h1>' in rendered
    assert '<h2 id="core-judgment">Core Judgment</h2>' in rendered
    assert '<a href="https://example.com/source">official source</a>' in rendered
    assert '<code>ratio_i</code>' in rendered
    assert '<pre><code class="language-python">' in rendered
    assert "<table>" in rendered
    assert "@media (max-width: 860px)" in rendered
    assert "document.getElementById" in rendered
    assert "document.querySelector(link.getAttribute('href'))" not in rendered
    assert "<pre># Research Brief" not in rendered


def test_record_dossier_evidence_renders_provenance_quotes_figures_and_evidence_bound_graph() -> None:
    insight = {
        "record_insight_contract_version": 2,
        "source_provenance": {
            "publisher": "OpenAI",
            "issuing_organization": "OpenAI",
            "artifact_type": "report",
            "title": "AI as a Scientific Collaborator",
            "published_at": "2026-01",
            "primary_source_url": "https://cdn.openai.com/report.pdf",
            "source_status": "verified_primary",
            "evidence_ids": ["doc_openai_report"],
        },
        "evidence_quotes": [
            {
                "quote": "weekly messages increased",
                "source_url": "https://cdn.openai.com/report.pdf",
                "locator": "page 2",
                "supports": "OpenAI reported usage growth in its sampled conversations.",
                "evidence_ids": ["chunk_report_page_2"],
            }
        ],
        "source_figures": {
            "status": "available",
            "items": [
                {
                    "title": "Scale of AI for science",
                    "asset_url": "assets/openai-ai-for-science-scale.png",
                    "source_url": "https://cdn.openai.com/report.pdf#page=2",
                    "locator": "page 2",
                    "caption": "Usage scale; this does not establish causal productivity gains.",
                    "evidence_ids": ["chunk_report_page_2"],
                }
            ],
            "reason": "",
        },
        "people_institution_lineage": {
            "entities": [
                {
                    "entity_id": "person_alex",
                    "name": "Alex Lupsasca",
                    "entity_type": "person",
                    "role_in_event": "profiled scientist",
                    "official_url": "https://lupsasca.com/",
                    "evidence_ids": ["doc_openai_report"],
                },
                {
                    "entity_id": "paper_hidden_symmetry",
                    "name": "Hidden Symmetry of Kerr Black Holes",
                    "entity_type": "paper",
                    "role_in_event": "case-study paper",
                    "official_url": "https://arxiv.org/abs/2506.05298",
                    "evidence_ids": ["doc_openai_report"],
                },
            ],
            "relations": [
                {
                    "source_entity": "person_alex",
                    "target_entity": "paper_hidden_symmetry",
                    "relation_type": "authored",
                    "claim": "The report links Lupsasca to the case-study paper.",
                    "evidence_ids": ["doc_openai_report"],
                    "confidence": 0.99,
                }
            ],
            "unresolved_relations": [],
        },
        "field_map": {
            "field_question": "How does model-assisted conjecture generation enter scientific validation?",
            "nodes": [
                {
                    "node_id": "ai_science",
                    "label": "AI for science",
                    "node_type": "field",
                    "evidence_ids": ["doc_openai_report"],
                }
            ],
            "edges": [],
            "frontier_gaps": ["Controlled evidence of research productivity remains unresolved."],
        },
    }

    rendered = "\n".join(_record_dossier_evidence_lines(insight))

    assert "**发布方**：[OpenAI](https://cdn.openai.com/report.pdf)" in rendered
    assert "**发布日期**：2026-01" in rendered
    assert '> “weekly messages increased”' in rendered
    assert "[page 2](https://cdn.openai.com/report.pdf)" in rendered
    assert "![Scale of AI for science](assets/openai-ai-for-science-scale.png)" in rendered
    assert "[查看原始图表](https://cdn.openai.com/report.pdf#page=2)" in rendered
    assert "[Alex Lupsasca](https://lupsasca.com/)" in rendered
    assert "`authored`" in rendered
    assert "Controlled evidence of research productivity remains unresolved." in rendered


def test_source_interaction_lines_keep_reply_author_text_and_canonical_links() -> None:
    record = SignalRecord(
        normalized_event_id="norm_x_parent",
        title="A research post",
        summary="Summary",
        source_url="https://x.com/author/status/123",
        source_id="src_x_author",
        source_name="Author X",
        source_type="personal_x",
        source_platform="x",
        score=90,
        score_status="accepted",
        fact_status="commentary_source",
        published_at="2026-08-09T00:00:00Z",
        topics=("topic_agent_runtime",),
        org_ids=(),
        history=(),
        branch="daily_brief",
        privacy_level="public",
        commentary_source=True,
        interactions=(
            {
                "interaction_type": "reply",
                "author_name": "Researcher Name",
                "author_handle": "researcher",
                "author_url": "https://x.com/researcher",
                "canonical_url": "https://x.com/researcher/status/789",
                "text": "The public trace and baseline are in the linked repository.",
                "value_score": 78.0,
            },
        ),
    )

    rendered = "\n".join(_source_interaction_lines(record))

    assert "[Researcher Name (@researcher)](https://x.com/researcher)" in rendered
    assert "[查看回帖](https://x.com/researcher/status/789)" in rendered
    assert "> The public trace and baseline" in rendered
    assert "价值分 `78.0`" in rendered


def test_recent_signal_block_places_facts_before_dossier_and_commentary_last() -> None:
    record = SignalRecord(
        normalized_event_id="norm_ai_scientific_collaborator",
        title="AI as a Scientific Collaborator",
        summary="OpenAI published a report about advanced science and mathematics use.",
        source_url="https://cdn.openai.com/report.pdf",
        source_name="OpenAI",
        source_id="src_openai",
        source_type="official_report",
        source_platform="web",
        score=95,
        score_status="accepted",
        fact_status="verified_primary",
        topics=("topic_ai_for_science",),
        org_ids=("org_openai",),
        history=(),
        branch="daily_brief",
        published_at="2026-01-01T00:00:00Z",
        privacy_level="public",
        commentary_source=False,
    )
    insight = {
        "normalized_event_id": record.normalized_event_id,
        "record_insight_contract_version": 2,
        "source_provenance": {
            "publisher": "OpenAI",
            "issuing_organization": "OpenAI",
            "artifact_type": "report",
            "title": record.title,
            "published_at": "2026-01",
            "primary_source_url": record.source_url,
            "source_status": "verified_primary",
            "evidence_ids": [record.normalized_event_id],
        },
        "evidence_quotes": [
            {
                "quote": "weekly messages increased",
                "source_url": record.source_url,
                "locator": "page 2",
                "supports": "reported usage growth",
                "evidence_ids": [record.normalized_event_id],
            }
        ],
        "source_figures": {"status": "not_available", "items": [], "reason": "Fixture omits images."},
        "people_institution_lineage": {"entities": [], "relations": [], "unresolved_relations": []},
        "field_map": {
            "field_question": "How should model-assisted science be evaluated?",
            "nodes": [],
            "edges": [],
            "frontier_gaps": ["Controlled productivity evidence remains unresolved."],
        },
        "reader_brief": {
            "event_background": "该报告分析了 2025 年匿名化对话样本，并给出使用规模与案例研究。",
            "core_judgment": "这是一份使用趋势与案例报告，不能直接当成总体科研生产率的因果证明。",
            "mechanism_walkthrough": "先从匿名对话识别高级科学和数学使用，再用案例说明模型如何参与问题构造、计算和验证。",
            "research_opportunity": "建立受控基准，测量模型对研究速度和错误率的净影响。",
            "experiment_path": "选择一个可复现任务，对比无模型、普通模型和带验证器的模型协作流程。",
            "personal_action_path": "复现一条案例链，并记录模型建议、人工验证和失败点。",
            "uncertainty_watchpoints": ["样本选择和生产率指标仍需独立验证。"],
        },
        "source_document_reading": {
            "key_claims": ["OpenAI reported growth in advanced science and mathematics usage."],
            "evidence_excerpts": [],
            "content_digest": "Primary report reading.",
        },
        "mechanism_explanation": "A source-grounded mechanism explanation with enough detail for the research reader.",
        "research_problem_reframe": {"research_question": "How much causal research productivity does verified model assistance add?"},
        "novelty_gap_map": {"gaps": ["No controlled productivity estimate."], "ignored_variables": ["selection effects"]},
        "method_transfer_candidates": [],
        "invention_hypotheses": [],
        "experiment_blueprints": [],
        "implementation_architecture": {"build_path": []},
        "personal_research_fit": {},
        "failure_modes": [],
        "next_build_tasks": [],
        "next_exploration_tasks": [],
    }
    analysis = AnalysisArtifact(
        topic_id="topic_ai_for_science",
        topic_title="AI for Science",
        status="pass",
        quality={},
        source_event_ids=(record.normalized_event_id,),
        artifact={
            "topic_id": "topic_ai_for_science",
            "record_insights": {record.normalized_event_id: insight},
            "source_links": [{"title": record.title, "url": record.source_url}],
        },
    )

    rendered = "\n".join(_recent_signal_block(1, record, analysis))

    assert rendered.index("#### 事件与背景") < rendered.index("2026-01，OpenAI 发布了")
    assert rendered.index("2026-01，OpenAI 发布了") < rendered.index("#### 原文内容读取")
    assert rendered.index("#### 原文内容读取") < rendered.index("weekly messages increased")
    assert rendered.index("weekly messages increased") < rendered.index("#### 研究领域图谱")
    assert rendered.index("#### 研究落点") < rendered.index("#### 评论与判断")
    assert "##### 提问 1" in rendered
    assert "##### 研究回复 1" in rendered
    assert "##### 提问 2" in rendered
    assert "##### 研究回复 2" in rendered
    assert "哪些结论仍不能成立" in rendered
    assert "事实：" not in rendered


def test_topic_digest_renders_completed_and_running_do_agent_work() -> None:
    analysis = AnalysisArtifact(
        topic_id="topic_autoresearch",
        topic_title="Karpathy AutoResearch",
        status="pass",
        artifact={
            "topic_id": "topic_autoresearch",
            "research_problem_reframe": {"research_question": "How should measured research loops generalize?"},
            "research_actions": {
                "completed_actions": [
                    {
                        "action_kind": "transfer_method",
                        "objective": "Transfer the measured keep/revert loop into collector improvement.",
                        "execution_summary": "Produced a bounded method-transfer blueprint with a fixed metric.",
                        "artifact_paths": ["/tmp/method-transfer.json"],
                    }
                ],
                "delegated_actions": [
                    {
                        "action_kind": "investigate_evidence",
                        "objective": "Find independent evidence about evaluator sensitivity.",
                        "status": "delegated",
                    }
                ],
                "active_actions": [
                    {
                        "action_kind": "trace_paper_lineage",
                        "objective": "Trace prior evaluator designs.",
                        "status": "queued_next_cycle",
                    }
                ],
                "blocked_actions": [],
            },
        },
        quality={"status": "pass"},
        source_event_ids=("event_autoresearch",),
    )

    text = "\n".join(_topic_research_digest_block(1, analysis))

    assert "#### 已完成的研究工作" in text
    assert "Transfer the measured keep/revert loop" in text
    assert "Produced a bounded method-transfer blueprint" in text
    assert "#### 正在推进的研究动作" in text
    assert "Find independent evidence about evaluator sensitivity" in text
    assert "Trace prior evaluator designs" in text


def test_report_loader_overlays_latest_do_agent_state_without_rebuilding_analysis(tmp_path: Path) -> None:
    db = tmp_path / "report-actions.sqlite"
    init_sqlite(db)
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute(
            """
            INSERT INTO research_topics
              (id, title, status, priority, raw_json, created_at, updated_at)
            VALUES ('topic_actions', 'Measured research loops', 'active', 'p0', '{}', 'now', 'now')
            """
        )
        conn.execute(
            """
            INSERT INTO analysis_artifacts
              (id, analysis_run_id, run_id, topic_id, status, artifact_json, quality_json,
               source_event_ids_json, artifact_path, created_at, updated_at)
            VALUES ('analysis_actions', 'analysis_run_actions', 'older_analysis_run',
                    'topic_actions', 'pass', '{"topic_id":"topic_actions"}',
                    '{"status":"pass"}', '["event_actions"]', NULL, 'now', 'now')
            """
        )
        conn.execute(
            """
            INSERT INTO research_action_items
              (id, cycle_id, topic_id, action_type, status, priority, target_ref_type,
               target_ref_id, action_json, created_at, updated_at)
            VALUES ('action_actions', 'cycle_actions', 'topic_actions', 'adopt_system_method',
                    'completed_validated', 'p0', 'research_action_candidate', 'candidate_actions',
                    ?, 'now', 'now')
            """,
            (
                json.dumps(
                    {
                        "candidate_id": "candidate_actions",
                        "action_kind": "adopt_system_method",
                        "objective": "Adopt measured keep/revert evaluation as a system method.",
                        "evidence_ids": ["event_actions"],
                        "outcome": {
                            "execution_summary": "Created a guarded AutoResearch adoption proposal.",
                            "artifact_paths": ["/tmp/adoption.json"],
                        },
                    }
                ),
            ),
        )
        conn.commit()

        loaded = _load_analysis_artifacts(conn, run_id="new_report_run")

    actions = loaded["topic_actions"].artifact["research_actions"]
    assert actions["completed_actions"][0]["action_kind"] == "adopt_system_method"
    assert actions["completed_actions"][0]["execution_summary"].startswith("Created a guarded")


def _insert_source(conn: sqlite3.Connection, *, source_id: str, name: str, source_type: str, platform: str) -> None:
    conn.execute(
        """
        INSERT INTO sources (id, name, type, platform, status, tier, parent_person_id, collector, raw_json)
        VALUES (?, ?, ?, ?, 'probation', 1, NULL, 'fixture', '{}')
        """,
        (source_id, name, source_type, platform),
    )


def _insert_signal(
    conn: sqlite3.Connection,
    *,
    source_id: str,
    raw_id: str,
    norm_id: str,
    candidate_id: str,
    title: str,
    summary: str,
    url: str,
    topics: list[str],
    final_score: float,
    score_status: str,
    fact_status: str,
    privacy_level: str | None = None,
) -> None:
    normalized = {
        "title": title,
        "summary": summary,
        "topic_ids": topics,
        "history": [{"date": "2026-05-15", "title": "Earlier point", "url": url + "?history=1"}],
        "published_at": "2026-06-03T10:00:00Z",
    }
    if privacy_level:
        normalized["privacy_level"] = privacy_level
    conn.execute(
        """
        INSERT INTO raw_events (id, source_id, url, title, fetched_at, provenance_json, raw_json)
        VALUES (?, ?, ?, ?, '2026-06-04T00:00:00Z', '{}', '{}')
        """,
        (raw_id, source_id, url, title),
    )
    conn.execute(
        """
        INSERT INTO normalized_events (id, raw_event_id, canonical_url, fingerprint, normalized_json)
        VALUES (?, ?, ?, ?, ?)
        """,
        (norm_id, raw_id, url, url, json.dumps(normalized, ensure_ascii=False, sort_keys=True)),
    )
    conn.execute(
        """
        INSERT INTO candidate_items
          (id, candidate_type, ref_type, ref_id, fingerprint, status, priority, evidence_json, evidence_count, first_seen_at, last_seen_at)
        VALUES (?, 'event', 'normalized_event', ?, ?, ?, 'p1', ?, 1, '2026-06-04T00:00:00Z', '2026-06-04T00:00:00Z')
        """,
        (
            candidate_id,
            norm_id,
            url,
            score_status,
            json.dumps({"source_id": source_id, "normalized": normalized}, ensure_ascii=False, sort_keys=True),
        ),
    )
    conn.execute(
        """
        INSERT INTO signal_scores
          (id, candidate_id, run_id, algorithm_version, features_json, final_score, noise_penalty, llm_adjustment, llm_review_json, explanation, status, created_at)
        VALUES (?, ?, 'report_family_test', 'signal-ranker-v1', '{}', ?, 0, 0, NULL, 'fixture', ?, '2026-06-04T00:00:00Z')
        """,
        (f"score_{candidate_id}", candidate_id, final_score, score_status),
    )
    conn.execute(
        """
        INSERT INTO signal_events (id, normalized_event_id, branch, score, signal_json)
        VALUES (?, ?, 'daily_brief', ?, ?)
        """,
        (
            f"sig_{candidate_id}",
            norm_id,
            final_score,
            json.dumps({"fact_status": fact_status}, ensure_ascii=False, sort_keys=True),
        ),
    )


def _insert_analysis_artifact(
    conn: sqlite3.Connection,
    *,
    topic_id: str,
    source_event_ids: list[str],
    source_url: str,
    status: str = "pass",
    chunk_sources: list[tuple[str, str]] | None = None,
    extra_artifact: dict[str, object] | None = None,
) -> None:
    chunk_sources = chunk_sources or [("Primary source", source_url)]
    artifact = {
        "topic_id": topic_id,
        "topic_title": topic_id,
        "source_evidence_ids": source_event_ids,
        "source_links": [{"title": "Primary source", "url": source_url, "layer": "fact", "privacy_level": "public"}],
        "question_tree": [
            {"id": "what_happened", "question": "What happened?", "answer_seed": "Fixture signal."},
            {"id": "mechanism", "question": "What mechanism explains it?", "answer_seed": "Fixture mechanism."},
        ],
        "research_context": {
            "summary": "This fixture has passed an analysis-first artifact gate and is ready for research-style rendering.",
            "evidence_count": len(source_event_ids),
            "source_types": ["research_page"],
        },
        "source_document_context": {
            "chunk_count": len(chunk_sources),
            "chunks": [
                {
                    "document_id": "doc_fixture",
                    "chunk_id": f"chunk_fixture_{index}",
                    "title": title,
                    "source_url": url,
                    "excerpt": "Grounded fixture excerpt for analysis-first rendering.",
                }
                for index, (title, url) in enumerate(chunk_sources)
            ],
        },
        "mechanism_explanation": (
            "The mechanism is explained before the renderer is allowed to write the note: source chunks are read first, "
            "the topic is reframed as a research problem, and the experiment plan gives the renderer concrete claims to preserve."
        ),
        "paper_walkthroughs": [
            {
                "title": "Agent Workflow Benchmark",
                "url": "https://arxiv.org/abs/2606.00001",
                "reading_plan": "Read abstract, method, validation, and limits.",
            }
        ],
        "people_graph_notes": {"summary": "The related people graph needs author and lab resolution.", "edge_count": 1},
        "finance_policy_links": {"summary": "No direct market catalyst in this fixture."},
        "lab_strategy": {
            "summary": "This topic is becoming a lab strategy signal rather than an isolated item.",
            "evidence_priority": ["official/lab/researcher sources", "papers/code", "researcher commentary"],
        },
        "paper_lineage": {
            "lineage_summary": "The paper lineage connects prior benchmark work to a follow-up implementation path.",
            "prior_work": [{"title": "Earlier benchmark", "url": "https://arxiv.org/abs/2605.00001"}],
            "follow_up_candidates": [{"title": "Implementation repo search", "url": "https://github.com/search?q=agent+workflow"}],
        },
        "reproduction_plan": {
            "dataset": "Use the benchmark dataset or build a small fixture if the original dataset is unavailable.",
            "code_availability": "Search official repo, author GitHub, Papers with Code, and project page.",
            "compute_estimate": "Start with a laptop-scale or single-GPU baseline before expanding.",
            "minimal_experiment": "Reproduce one baseline result and one ablation tied to the central claim.",
            "evaluation_metric": "Use the paper's primary metric plus one failure-mode metric.",
        },
        "latent_connections": [
            {
                "connection": "The signal links paper evaluation, agent artifacts, and human-readable workflow reports.",
                "layer": "inference",
                "evidence_ids": source_event_ids,
            }
        ],
        "hypotheses": [
            {
                "title": "Agent workflow artifacts may become a reproducibility layer.",
                "layer": "inference",
                "confidence": 0.7,
                "evidence_ids": source_event_ids,
            }
        ],
        "contradictions": [
            {
                "claim": "The workflow looks mature.",
                "counterpoint": "The fixture still needs independent adoption evidence.",
                "evidence_ids": source_event_ids,
            }
        ],
        "opportunity_vectors": [
            {
                "opportunity": "Turn the method into a small reproducible benchmark note.",
                "why_now": "The topic has both paper and workflow evidence.",
            }
        ],
        "research_problem_reframe": {
            "research_question": "How can workflow artifacts become a falsifiable reproducibility layer for agent research?",
            "why_this_is_research": "It can be evaluated through recovery rate, reuse, and failure detection rather than only prose quality.",
        },
        "novelty_gap_map": {
            "gaps": ["Agent reports rarely measure artifact reuse as a reproducibility variable."],
            "ignored_variables": ["human correction cost", "failure recovery", "artifact schema stability"],
        },
        "method_transfer_candidates": [
            {
                "method": "artifact_centered_agent_loop",
                "target_domain": "research notebooks",
                "how_to_try": "Use the same artifact protocol for paper reproduction notes.",
            }
        ],
        "expert_lens_debate": {
            "consensus": [
                {"point": "多研究视角都同意这里的核心不是 headline，而是 artifact 是否能变成可复现实验对象。"},
                {"point": "需要把单条信息转成可度量的研究 workflow，而不是只写摘要。"},
            ],
            "disagreement": [
                {"axis": "Karpathy-style minimal build loop 更重视先跑起来；Kaiming-style representation lens 更重视 ablation 和 metric。"}
            ],
            "blind_spots": [
                {"risk": "如果没有 corpus-grounded expert evidence，lens 可能只是换语气。"}
            ],
            "combined_experiments": [
                {
                    "title": "Cross-lens artifact recovery benchmark",
                    "dataset": "Ten agent research tasks with saved artifacts.",
                    "baseline": "neutral baseline only",
                    "metric": "recovery rate and experiment specificity",
                    "minimal_experiment": "Run the same tasks with and without expert-lens debate.",
                    "falsification": "No improvement over neutral baseline.",
                }
            ],
            "winning_lens_contributions": [
                {"lens": "minimal_builder_systems_lens", "contribution": "Turn the signal into the smallest runnable recovery test."}
            ],
            "rejected_lens_claims": [
                {"claim": "Persona labels alone improve research depth.", "reason": "Unsupported without expert corpus and debate trace."}
            ],
            "next_exploration_tasks": [
                {"task": "Collect more source corpus for each selected research lens."}
            ],
        },
        "invention_hypotheses": [
            {
                "title": "Artifact-centered agent loops can reduce recovery cost in long research tasks.",
                "claim": "Structured artifacts make resuming and auditing agent work easier.",
                "predicted_observation": "Recovery rate improves when artifacts are first-class.",
            },
            {
                "title": "A small artifact benchmark can reveal agent workflow brittleness.",
                "claim": "Failures cluster around missing state, weak provenance, and renderer-first output.",
            },
            {
                "title": "Research notebooks can reuse agent artifact schemas.",
                "claim": "The same schema can bridge daily intelligence and reproducible research.",
            },
        ],
        "experiment_blueprints": [
            {
                "tier": "smoke_test",
                "title": "1-day artifact recovery smoke test",
                "dataset": "Ten long-running agent tasks with saved artifacts.",
                "code_plan": "Write a fixture runner and recovery evaluator.",
                "compute_estimate": "Laptop-scale.",
                "evaluation_metric": "task recovery rate and missing-context count",
                "falsification_criteria": "No recovery improvement over plain markdown summaries.",
            },
            {
                "tier": "extension",
                "title": "Artifact schema transfer project",
                "dataset": "Paper reproduction notes plus agent workflow traces.",
                "code_plan": "Build an artifact-to-Obsidian renderer and ablation.",
                "compute_estimate": "Laptop-scale plus optional API calls.",
                "evaluation_metric": "reuse rate, correction cost, and audit completeness",
                "falsification_criteria": "The schema fails to transfer outside agent workflow tasks.",
            },
        ],
        "experiment_results": {
            "run_id": "report_family_test",
            "topic_id": topic_id,
            "counts": {"total": 2, "research_outcome": 1, "blueprint_validation": 1},
            "research_outcomes": [
                {
                    "experiment_run_id": "experiment_measured_fixture",
                    "title": "Measured artifact recovery benchmark",
                    "measurement_class": "research_outcome",
                    "evaluation_status": "passed",
                    "finding": "Recovery rate improved from 0.50 to 0.80 on the declared fixture.",
                    "metric": {
                        "metric_name": "recovery_rate",
                        "baseline_score": 0.5,
                        "candidate_score": 0.8,
                        "delta": 0.3,
                    },
                    "decision_type": "keep_proposal",
                    "evidence_ids": source_event_ids,
                }
            ],
            "implementation_validations": [],
            "blueprint_validations": [
                {
                    "experiment_run_id": "experiment_blueprint_fixture",
                    "title": "Blueprint executability check",
                    "measurement_class": "blueprint_validation",
                    "evaluation_status": "passed",
                    "finding": "The blueprint contains the required runnable fields.",
                    "metric": {"metric_name": "blueprint_executability", "candidate_score": 0.9},
                    "decision_type": "keep_proposal",
                    "evidence_ids": source_event_ids,
                }
            ],
        },
        "implementation_architecture": {
            "build_path": ["Define artifact schema.", "Implement fixture runner.", "Measure recovery and audit quality."],
            "components": ["artifact store", "runner", "evaluator"],
        },
        "personal_research_fit": {
            "why_it_matters_for_user": "This can become a StudyOS-backed research workflow benchmark instead of another summary note.",
            "study_path": ["artifact schema", "agent evaluation", "research notebook design"],
        },
        "failure_modes": [
            {"mode": "template_without_measurement", "test": "Require recovery metrics."}
        ],
        "next_build_tasks": [
            {"task_type": "build_fixture", "title": "Create artifact recovery fixture suite", "status": "candidate"}
        ],
        "next_exploration_tasks": [
            {
                "task_type": "paper_lineage_search",
                "query": "agent workflow benchmark prior work follow-up code",
                "status": "candidate",
                "rationale": "Find the surrounding research lineage before writing conclusions.",
            }
        ],
        "record_insights": {
            event_id: {
                "normalized_event_id": event_id,
                "title": f"Record-local analysis for {event_id}",
                "source_url": source_url,
                "source_document_reading": {
                    "document_count": 1,
                    "chunk_count": 1,
                    "primary_sources": [{"document_id": "doc_fixture", "title": "Primary source", "source_url": source_url}],
                    "key_claims": [
                        "The source-specific record describes a concrete research workflow artifact that should be tested through recovery, reuse, and failure-localization metrics."
                    ],
                    "evidence_excerpts": [
                        {
                            "title": "Primary source",
                            "source_url": source_url,
                            "excerpt": "The record describes a concrete research workflow artifact with enough original text to ground a card.",
                        }
                    ],
                    "content_digest": "This record-specific digest comes from matching source chunks, not from a topic-level template.",
                },
                "mechanism_explanation": (
                    "This exact record is useful because it can be turned into a measurable artifact loop: capture the source, "
                    "preserve the evidence, test whether the artifact can be reused, and measure where recovery or reproduction fails."
                ),
                "research_problem_reframe": {
                    "domain": "research workflow",
                    "research_question": "Can this exact source artifact reduce recovery cost and improve reproducibility compared with a plain summary?",
                    "why_this_is_research": "It has a measurable baseline, intervention, metric, and falsification path.",
                },
                "novelty_gap_map": {
                    "gaps": ["Most summaries do not measure artifact reuse or recovery quality for this exact source."],
                    "ignored_variables": ["baseline quality", "human correction cost", "failure localization"],
                },
                "method_transfer_candidates": [
                    {
                        "source_domain": "research workflow",
                        "target_domain": "paper reproduction",
                        "how_to_try": "Use the same source-chunk-to-experiment loop on one paper walkthrough.",
                        "first_metric": "recovery rate and missing-evidence count",
                    }
                ],
                "invention_hypotheses": [
                    {
                        "title": "Record-local chunk reading reduces topic drift.",
                        "claim": "A card grounded in matching chunks should contain fewer wrong mechanisms than a topic-only artifact.",
                        "layer": "inference",
                        "confidence": 0.66,
                        "evidence_ids": [event_id],
                    }
                ],
                "experiment_blueprints": [
                    {
                        "tier": "smoke_test",
                        "title": "Record-local artifact recovery smoke test",
                        "dataset": "This record's source chunks plus one topic-only baseline card.",
                        "minimal_experiment": "Render the same record with and without record_insights, then compare topic drift and missing-evidence count.",
                        "evaluation_metric": "topic mismatch rate, missing-evidence count, and experiment specificity",
                        "falsification_criteria": "The record-local card is not more specific than the topic-only baseline.",
                    }
                ],
                "implementation_architecture": {
                    "build_path": [
                        "Load matching source chunks for the exact record.",
                        "Render a topic-only baseline and a record-local research card.",
                        "Score both outputs for topic drift, missing evidence, and experiment specificity.",
                    ],
                    "components": ["chunk matcher", "record insight repair task", "report renderer"],
                },
                "personal_research_fit": {
                    "why_it_matters_for_user": "This turns a source item into a measurable StudyOS research workflow instead of a generic daily note.",
                    "study_path": ["record-local retrieval", "analysis artifact quality gates", "research workflow evaluation"],
                },
                "failure_modes": [
                    {
                        "mode": "topic_level_template_leak",
                        "description": "The renderer may write a generic topic card without explaining the actual record.",
                    }
                ],
                "next_build_tasks": [
                    {
                        "task_type": "report_gate_eval",
                        "title": "Add a fixture that compares topic-only and record-local cards",
                        "status": "candidate",
                    }
                ],
                "next_exploration_tasks": [
                    {
                        "task_type": "record_insight_repair",
                        "query": f"{event_id} source claims experiment benchmark implementation",
                        "rationale": "Keep deepening the exact source record before broad synthesis.",
                        "status": "candidate",
                    }
                ],
            }
            for event_id in source_event_ids
        },
        "implementation_steps": ["Open the source.", "Backfill the topic.", "Turn the result into a reproducible task."],
        "learning_prerequisites": ["source reading", "paper background", "evaluation criteria"],
        "inferences": [{"type": "inference", "text": "Fixture inference.", "confidence": 0.8}],
        "forecasts": [{"text": "Track follow-up adoption.", "horizon": "30-90d"}],
        "qa_findings": {"summary": "No blockers.", "blockers": []},
        "render_hints": {"daily_card_style": "research_report_card", "hide_dashboard_metadata": True},
    }
    if extra_artifact:
        artifact.update(extra_artifact)
    quality = {
        "rubric_version": "analysis-first-rubric-v1",
        "status": status,
        "threshold": 0.7,
        "weighted_score": 0.86,
        "blockers": [],
        "scores": {
            "source_grounding": 1.0,
            "mechanism_depth": 0.85,
            "background_teaching_value": 0.85,
            "graph_linkage": 0.75,
            "cross_domain_connection": 0.75,
            "implementation_usefulness": 0.9,
            "uncertainty_handling": 0.85,
            "forecast_specificity": 0.8,
        },
    }
    conn.execute(
        """
        INSERT INTO analysis_artifacts
          (id, analysis_run_id, run_id, topic_id, status, artifact_json, quality_json,
           source_event_ids_json, artifact_path, created_at, updated_at)
        VALUES (?, 'analysis_report_family_test', 'report_family_test', ?, ?, ?, ?, ?, NULL,
                '2026-06-04T00:00:00Z', '2026-06-04T00:00:00Z')
        """,
        (
            f"analysis_artifact_{topic_id}",
            topic_id,
            status,
            json.dumps(artifact, ensure_ascii=False, sort_keys=True),
            json.dumps(quality, ensure_ascii=False, sort_keys=True),
            json.dumps(source_event_ids, ensure_ascii=False),
        ),
    )


def test_load_topic_timeline_deduplicates_same_source_record(tmp_path: Path) -> None:
    db = tmp_path / "run.sqlite"
    init_sqlite(db)
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute(
            """
            INSERT INTO research_topics (id, title, status, priority, raw_json, created_at, updated_at)
            VALUES ('topic_ai_for_science', 'AI for Science', 'active', 'p1', '{}',
                    '2026-06-04T00:00:00Z', '2026-06-04T00:00:00Z')
            """
        )
        rows = [
            ("tl_1", "norm_1", 0.91),
            ("tl_2", "norm_2", 0.88),
            ("tl_3", "norm_3", 0.70),
        ]
        for row_id, ref_id, importance in rows:
            conn.execute(
                """
                INSERT INTO topic_timeline
                  (id, topic_id, event_date, title, ref_id, source_url, layer, importance, raw_json)
                VALUES (?, 'topic_ai_for_science', '2026-03-10',
                        'Automated Standardization of Legacy Biomedical Metadata Using an Ontology-Constrained LLM Agent',
                        ?, 'https://arxiv.org/abs/2604.08552v2', 'fact', ?, '{}')
                """,
                (row_id, ref_id, importance),
            )
        conn.commit()

        timeline = _load_topic_timeline(conn, limit=10)

    assert len(timeline) == 1
    assert timeline[0].title == "Automated Standardization of Legacy Biomedical Metadata Using an Ontology-Constrained LLM Agent"
    assert timeline[0].importance == 0.91


def test_source_index_deduplicates_canonical_urls() -> None:
    records = [
        SignalRecord(
            normalized_event_id="norm_a",
            title="Tracked article",
            summary="",
            source_url="https://example.com/research/post?utm_source=x#section",
            source_name="Example",
            source_id="src_example",
            source_type="research_page",
            source_platform="web",
            score=90,
            score_status="accepted",
            fact_status="candidate_signal",
            topics=("topic_research_workflow",),
            org_ids=(),
            history=(),
            branch="daily_brief",
            published_at="2026-06-04T00:00:00Z",
            privacy_level="public",
            commentary_source=False,
        ),
        SignalRecord(
            normalized_event_id="norm_b",
            title="Tracked article duplicate",
            summary="",
            source_url="https://example.com/research/post",
            source_name="Example",
            source_id="src_example",
            source_type="research_page",
            source_platform="web",
            score=89,
            score_status="accepted",
            fact_status="candidate_signal",
            topics=("topic_research_workflow",),
            org_ids=(),
            history=(),
            branch="daily_brief",
            published_at="2026-06-04T00:00:00Z",
            privacy_level="public",
            commentary_source=False,
        ),
        SignalRecord(
            normalized_event_id="norm_c",
            title="arXiv versioned paper",
            summary="",
            source_url="https://arxiv.org/abs/2606.20554v2",
            source_name="arXiv",
            source_id="src_arxiv",
            source_type="paper_index",
            source_platform="web",
            score=88,
            score_status="accepted",
            fact_status="candidate_signal",
            topics=("topic_research_workflow",),
            org_ids=(),
            history=(),
            branch="daily_brief",
            published_at="2026-06-04T00:00:00Z",
            privacy_level="public",
            commentary_source=False,
        ),
        SignalRecord(
            normalized_event_id="norm_d",
            title="arXiv canonical paper",
            summary="",
            source_url="https://arxiv.org/abs/2606.20554",
            source_name="arXiv",
            source_id="src_arxiv",
            source_type="paper_index",
            source_platform="web",
            score=87,
            score_status="accepted",
            fact_status="candidate_signal",
            topics=("topic_research_workflow",),
            org_ids=(),
            history=(),
            branch="daily_brief",
            published_at="2026-06-04T00:00:00Z",
            privacy_level="public",
            commentary_source=False,
        ),
        SignalRecord(
            normalized_event_id="norm_e",
            title="arXiv PDF duplicate",
            summary="",
            source_url="https://arxiv.org/pdf/2606.20554v3.pdf",
            source_name="arXiv",
            source_id="src_arxiv",
            source_type="paper_index",
            source_platform="web",
            score=86,
            score_status="accepted",
            fact_status="candidate_signal",
            topics=("topic_research_workflow",),
            org_ids=(),
            history=(),
            branch="daily_brief",
            published_at="2026-06-04T00:00:00Z",
            privacy_level="public",
            commentary_source=False,
        ),
        SignalRecord(
            normalized_event_id="norm_x_original",
            title="Researcher X post",
            summary="",
            source_url="https://x.com/drfeifei/status/2062247238143996275?s=46",
            source_name="X",
            source_id="src_x",
            source_type="personal_x",
            source_platform="x",
            score=80,
            score_status="accepted",
            fact_status="commentary_source",
            topics=("topic_people_labs",),
            org_ids=(),
            history=(),
            branch="daily_brief",
            published_at="2026-06-04T00:00:00Z",
            privacy_level="public",
            commentary_source=True,
        ),
        SignalRecord(
            normalized_event_id="norm_x_mirror",
            title="Researcher X post mirror",
            summary="",
            source_url="https://fxtwitter.com/drfeifei/status/2062247238143996275",
            source_name="FxTwitter",
            source_id="src_fxtwitter",
            source_type="x_mirror",
            source_platform="x",
            score=79,
            score_status="accepted",
            fact_status="commentary_source",
            topics=("topic_people_labs",),
            org_ids=(),
            history=(),
            branch="daily_brief",
            published_at="2026-06-04T00:00:00Z",
            privacy_level="public",
            commentary_source=True,
        ),
        SignalRecord(
            normalized_event_id="norm_youtube_watch",
            title="AI Ascent video",
            summary="",
            source_url="https://www.youtube.com/watch?v=abc123&utm_source=feed",
            source_name="YouTube",
            source_id="src_youtube",
            source_type="video",
            source_platform="youtube",
            score=78,
            score_status="accepted",
            fact_status="candidate_signal",
            topics=("topic_ai_research_methods",),
            org_ids=(),
            history=(),
            branch="daily_brief",
            published_at="2026-06-04T00:00:00Z",
            privacy_level="public",
            commentary_source=False,
        ),
        SignalRecord(
            normalized_event_id="norm_youtube_short",
            title="AI Ascent video duplicate",
            summary="",
            source_url="https://youtu.be/abc123?t=40",
            source_name="YouTube",
            source_id="src_youtube",
            source_type="video",
            source_platform="youtube",
            score=77,
            score_status="accepted",
            fact_status="candidate_signal",
            topics=("topic_ai_research_methods",),
            org_ids=(),
            history=(),
            branch="daily_brief",
            published_at="2026-06-04T00:00:00Z",
            privacy_level="public",
            commentary_source=False,
        ),
    ]

    index = _source_index(
        records,
        extra_links=[
            {"title": "Internal synthesis", "url": "getinfo://exploration-synthesis/task_1"},
            {"title": "Local artifact", "url": "file:///tmp/source.md"},
        ],
    )

    assert len(index) == 4
    assert "Tracked article" in index[0]
    assert "arXiv versioned paper" in index[1]
    assert "Researcher X post" in index[2]
    assert "AI Ascent video" in index[3]
    assert "PDF duplicate" not in "\n".join(index)
    assert "FxTwitter" not in "\n".join(index)
    assert "short" not in "\n".join(index)
    assert "getinfo://" not in "\n".join(index)
    assert "file://" not in "\n".join(index)


def test_recent_signal_block_hides_internal_trace_and_placeholder_text() -> None:
    record = SignalRecord(
        normalized_event_id="norm_tracey",
        title="Research note with missing body",
        summary="Source-document chunks available: 0.",
        source_url="https://example.com/research/missing-body",
        source_name="Example Lab",
        source_id="src_example_lab",
        source_type="research_page",
        source_platform="web",
        score=91,
        score_status="accepted",
        fact_status="candidate_signal",
        topics=("topic_ai_for_science",),
        org_ids=(),
        history=(),
        branch="daily_brief",
        published_at="2026-06-04T00:00:00Z",
        privacy_level="public",
        commentary_source=False,
    )
    analysis = AnalysisArtifact(
        topic_id="topic_ai_for_science",
        topic_title="AI for Science",
        status="pass",
        quality={},
        source_event_ids=("norm_tracey",),
        artifact={
            "topic_id": "topic_ai_for_science",
            "source_links": [{"title": "Example source", "url": "https://example.com/research/missing-body"}],
            "question_tree": [
                {"question": "What happened, and what is the original evidence?"},
                {"question": "Which original-document chunks ground this analysis?"},
            ],
            "research_context": {"summary": "Current artifact was produced by a shallow fallback."},
            "people_graph_notes": {"summary": "0 graph edges are attached to this topic."},
            "finance_policy_links": {"summary": "No direct market evidence yet."},
            "lab_strategy": {"summary": "Source-document chunks available: 0."},
            "paper_lineage": {"lineage_summary": "Source document chunks available: 0."},
            "record_insights": {
                "norm_tracey": {
                    "title": "Research note with missing body",
                    "source_url": "https://example.com/research/missing-body",
                    "domain_profile": {
                        "domain": "AI for Science",
                        "learning_prerequisites": ["Which original-document chunks ground this analysis?"],
                    },
                    "source_document_reading": {
                        "key_claims": ["Source-document chunks available: 0."],
                        "content_digest": "Current artifact was produced by a shallow fallback.",
                        "evidence_excerpts": [
                            {
                                "title": "Debug chunk",
                                "source_url": "getinfo://internal/chunk",
                                "excerpt": "Source-document chunks available: 0.",
                            }
                        ],
                    },
                    "mechanism_explanation": "What mechanism, architecture, or workflow explains this signal?",
                    "research_problem_reframe": {
                        "research_question": "What happened, and what is the original evidence?",
                    },
                    "invention_hypotheses": [
                        {"title": "Current artifact should not become report prose."},
                    ],
                    "next_exploration_tasks": [
                        {
                            "task_type": "record_specific_deepening",
                            "query": "Backfill this exact record before using topic-level synthesis.",
                            "rationale": "record-specific source reread is missing.",
                        }
                    ],
                }
            },
        },
    )

    text = "\n".join(_recent_signal_block(1, record, analysis))

    assert "Source-document chunks available" not in text
    assert "Source document chunks available" not in text
    assert "Current artifact" not in text
    assert "What happened" not in text
    assert "Which original-document chunks" not in text
    assert "What mechanism, architecture" not in text
    assert "0 graph edges" not in text
    assert "No direct market evidence yet" not in text
    assert "record-specific source reread" not in text
    assert "Backfill this exact record" not in text
    assert "getinfo://" not in text
    assert "需要补采原文正文" in text
    assert "围绕本条记录补证据" in text


def test_source_index_does_not_expand_unrelated_topic_sources_for_watchlist_record() -> None:
    record = SignalRecord(
        normalized_event_id="norm_watch",
        title="Focused watchlist paper",
        summary="A focused candidate that still needs record-level analysis.",
        source_url="https://example.com/focused-paper",
        source_name="Focused Source",
        source_id="src_focused",
        source_type="paper_index",
        source_platform="arxiv",
        score=80,
        score_status="shortlisted",
        fact_status="candidate_signal",
        topics=("topic_ai_for_science",),
        org_ids=(),
        history=(),
        branch="daily_brief",
        published_at="2026-06-04T00:00:00Z",
        privacy_level="public",
        commentary_source=False,
    )
    analysis = AnalysisArtifact(
        topic_id="topic_ai_for_science",
        topic_title="AI for Science",
        status="pass",
        quality={},
        source_event_ids=("norm_watch",),
        artifact={
            "topic_id": "topic_ai_for_science",
            "source_links": [
                {"title": "Focused paper", "url": "https://example.com/focused-paper"},
                {"title": "Unrelated topic background", "url": "https://example.com/unrelated-topic-background"},
            ],
            "source_document_context": {
                "chunk_count": 2,
                "chunks": [
                    {
                        "title": "Focused watchlist paper",
                        "source_url": "https://example.com/focused-paper",
                        "excerpt": "This chunk belongs to the focused record and is safe to list.",
                    },
                    {
                        "title": "Unrelated topic chunk",
                        "source_url": "https://example.com/unrelated-topic-chunk",
                        "excerpt": "This chunk belongs to a broader topic artifact, not this record.",
                    },
                ],
            },
            "paper_lineage": {
                "source_document_chunks": [
                    {
                        "title": "Unrelated lineage paper",
                        "source_url": "https://example.com/unrelated-lineage",
                        "excerpt": "A paper from topic lineage but not the focused record.",
                    }
                ]
            },
        },
    )

    source_index = "\n".join(
        _source_index(
            [],
            extra_records=[record],
            analysis_by_topic={"topic_ai_for_science": analysis},
        )
    )

    assert "https://example.com/focused-paper" in source_index
    assert "unrelated-topic-background" not in source_index
    assert "unrelated-topic-chunk" not in source_index
    assert "unrelated-lineage" not in source_index


def test_build_report_family_generates_three_products(tmp_path: Path) -> None:
    db = tmp_path / "run.sqlite"
    init_sqlite(db)
    project_root = tmp_path
    (project_root / "config").mkdir()
    (project_root / "artifacts" / "runs" / "2026-06-04" / "report_family_test").mkdir(parents=True)
    output_products_src = Path.cwd() / "config" / "output-products.yaml"
    (project_root / "config" / "output-products.yaml").write_text(output_products_src.read_text(encoding="utf-8"), encoding="utf-8")

    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _insert_source(conn, source_id="src_openai_research", name="OpenAI Research", source_type="research_page", platform="web")
        _insert_source(conn, source_id="src_x_simonw", name="Simon Willison X", source_type="personal_x", platform="x")
        _insert_source(conn, source_id="src_zhihu_collection_747285069", name="Zhihu Collection", source_type="personal_collection", platform="zhihu")
        _insert_signal(
            conn,
            source_id="src_openai_research",
            raw_id="raw_research",
            norm_id="norm_research",
            candidate_id="cand_research",
            title="AI as a Scientific Collaborator",
            summary="Official research workflow paper with benchmark and validation.",
            url="https://openai.com/research/scientific-collaborator",
            topics=["topic_ai_for_science", "topic_research_workflow"],
            final_score=88.0,
            score_status="accepted",
            fact_status="candidate_signal",
        )
        _insert_signal(
            conn,
            source_id="src_openai_research",
            raw_id="raw_research_dup",
            norm_id="norm_research_dup",
            candidate_id="cand_research_dup",
            title="AI as a Scientific Collaborator",
            summary="The same research item arrived through a duplicate normalized event and must not render twice.",
            url="https://openai.com/research/scientific-collaborator#duplicate-entry",
            topics=["topic_ai_for_science", "topic_research_workflow"],
            final_score=82.0,
            score_status="accepted",
            fact_status="candidate_signal",
        )
        _insert_signal(
            conn,
            source_id="src_x_simonw",
            raw_id="raw_x",
            norm_id="norm_x",
            candidate_id="cand_x",
            title="Hosted agent systems need visible artifacts",
            summary="Commentary on why HTML artifacts matter for long-running agent workflows.",
            url="https://x.com/simonw/status/123",
            topics=["topic_agent_runtime", "topic_human_loop_artifacts"],
            final_score=74.0,
            score_status="shortlisted",
            fact_status="commentary_source",
        )
        _insert_signal(
            conn,
            source_id="src_zhihu_collection_747285069",
            raw_id="raw_private",
            norm_id="norm_private",
            candidate_id="cand_private",
            title="Zhihu private learning signal",
            summary="Private MLSys reading list and notes.",
            url="https://www.zhihu.com/question/1/answer/2",
            topics=["topic_learning_path", "topic_research_workflow"],
            final_score=68.0,
            score_status="shortlisted",
            fact_status="private_personalized_signal",
            privacy_level="private_personalized",
        )
        conn.execute(
            """
            INSERT INTO publications (id, entity_id, title, canonical_url, pdf_url, venue, published_at, doi, arxiv_id, raw_json)
            VALUES ('pub_1', NULL, 'Agent Workflow Benchmark', 'https://arxiv.org/abs/2606.00001', NULL, 'arXiv', '2026-06-02', NULL, '2606.00001', ?)
            """,
            (
                json.dumps(
                    {
                        "summary": "This paper studies agent workflow artifacts as a measurable reproducibility layer, focusing on recovery, auditability, and schema stability.",
                        "authors": ["Simon Willison", "New Researcher"],
                        "topic_ids": ["topic_research_workflow"],
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        _insert_analysis_artifact(
            conn,
            topic_id="topic_research_workflow",
            source_event_ids=["norm_research", "norm_research_dup", "norm_private"],
            source_url="https://openai.com/research/scientific-collaborator",
            chunk_sources=[
                ("AI as a Scientific Collaborator", "https://openai.com/research/scientific-collaborator"),
                ("Zhihu private learning signal", "https://www.zhihu.com/question/1/answer/2"),
            ],
        )
        _insert_analysis_artifact(
            conn,
            topic_id="topic_agent_runtime",
            source_event_ids=["norm_x"],
            source_url="https://x.com/simonw/status/123",
            chunk_sources=[("Hosted agent systems need visible artifacts", "https://x.com/simonw/status/123")],
        )
        conn.commit()

        result = build_report_family(
            conn,
            run_id="report_family_test",
            artifact_dir=project_root / "artifacts" / "runs" / "2026-06-04" / "report_family_test",
            project_root=project_root,
            products_path=project_root / "config" / "output-products.yaml",
        )

        report_dir = Path(result["report_dir"])
        obsidian_note = report_dir / "ai-daily-brief.obsidian-private.zh.md"
        research_note = report_dir / "research-brief.zh.md"
        english_note = report_dir / "ai-daily-brief.en.md"

        assert result["status"] == "repair_proposed"
        assert result["edition"]["status"] == "degraded_coverage"
        assert result["edition"]["coverage"]["headline_count"] == 3
        assert result["edition"]["coverage"]["dossier_count"] == 3
        assert Path(result["edition"]["manifest_path"]).exists()
        assert obsidian_note.exists()
        assert research_note.exists()
        assert english_note.exists()
        obsidian_text = obsidian_note.read_text(encoding="utf-8")
        research_text = research_note.read_text(encoding="utf-8")
        english_text = english_note.read_text(encoding="utf-8")
        assert "> [!info]- English snapshot" in obsidian_text
        assert "#### 原文内容读取" in obsidian_text
        assert "#### 技术 / 论文 / 机制讲解" in obsidian_text
        assert "#### Lab strategy" in obsidian_text
        assert "#### Paper lineage" in obsidian_text
        assert "#### Research invention mining" in obsidian_text
        assert "可转化的科研问题" in obsidian_text
        assert "可验证假设" in obsidian_text
        assert "invention hypothesis：" not in obsidian_text
        assert "#### Cross-lens debate / 多研究视角" in obsidian_text
        assert "Cross-lens artifact recovery benchmark" in obsidian_text
        assert "Persona labels alone improve research depth" in obsidian_text
        assert "#### Experiment blueprints" in obsidian_text
        assert "#### 本轮已执行实验与测量结果" in obsidian_text
        assert "Measured artifact recovery benchmark" in obsidian_text
        assert "蓝图准备度验证，不是科研结果" in obsidian_text
        assert "Measured experiment results" in english_text
        assert "Blueprint readiness validation, not a research outcome" in english_text
        assert "#### Reproduction / experiment plan" in obsidian_text
        assert "#### 潜在联系与机会" in obsidian_text
        assert "#### 下一轮探索任务" in obsidian_text
        assert "#### 我会直接这样学习、复现、实验或拓展" in obsidian_text
        assert "来源类型：" not in obsidian_text
        assert "中文判断：" not in obsidian_text
        assert "后续建议：" not in obsidian_text
        assert "Signal score" not in obsidian_text
        assert "What happened" not in obsidian_text
        assert "Which original-document chunks" not in obsidian_text
        assert "What background must be taught" not in obsidian_text
        assert "What mechanism, architecture" not in obsidian_text
        assert "Which people, labs" not in obsidian_text
        assert "What should be learned" not in obsidian_text
        assert "Backfill this exact record" not in obsidian_text
        assert "dashboard 统计" not in obsidian_text
        assert "WebUI/debug" not in obsidian_text
        assert "record-specific source reread" not in obsidian_text
        research_card_headings = [
            line for line in obsidian_text.splitlines()
            if line.startswith("### ") and "AI as a Scientific Collaborator" in line
        ]
        assert len(research_card_headings) == 1
        assert "## Research Thesis" in research_text
        assert "## Candidate Paper Queue" in research_text
        assert "当前没有通过全文 chunk 门的 Key Paper" in research_text
        assert "补齐前不写成长篇论文讲解" in research_text
        assert "#### 当前已知内容" not in research_text
        assert "#### 当前证据边界" not in research_text
        assert "#### 下一轮深挖要补齐" not in research_text
        assert "#### 进入深挖队列的任务" not in research_text
        assert "不把它包装成完整论文讲解" not in research_text
        assert "analysis-first gate" not in research_text
        assert "系统应该先把它同步为一个阅读任务" not in research_text
        assert "这篇论文进入 brief 时" not in research_text
        assert research_text.count("## Open Questions") == 1
        assert "## Source Index" in research_text
        research_source_index = research_text.split("## Source Index", 1)[1]
        assert "Agent Workflow Benchmark" in research_source_index
        assert "https://arxiv.org/abs/2606.00001" in research_source_index
        assert "AI as a Scientific Collaborator" in research_source_index
        english_text = english_note.read_text(encoding="utf-8")
        assert "Cross-lens debate" in english_text
        assert "## Source Index" in english_text
        assert "Backfill this exact record" not in english_text
        assert "record-specific source reread" not in english_text
        assert "Cross-lens artifact recovery benchmark" in english_text
        assert "> [!info]" not in english_text

        report_count = conn.execute("SELECT COUNT(*) FROM report_outputs").fetchone()[0]
        product_count = conn.execute("SELECT COUNT(*) FROM content_products").fetchone()[0]
        assert report_count == 3
        assert product_count >= 3
        quality_count = conn.execute("SELECT COUNT(*) FROM quality_reports WHERE run_id = 'report_family_test'").fetchone()[0]
        assert quality_count == 1
        edition_count = conn.execute(
            "SELECT COUNT(*) FROM daily_editions WHERE run_id = 'report_family_test'"
        ).fetchone()[0]
        edition_item_count = conn.execute(
            "SELECT COUNT(*) FROM daily_edition_items"
        ).fetchone()[0]
        assert edition_count == 1
        assert edition_item_count == 3
        gate_path = project_root / "artifacts" / "runs" / "2026-06-04" / "report_family_test" / "report-promotion-gate.json"
        assert gate_path.exists()
        gate = json.loads(gate_path.read_text(encoding="utf-8"))
        assert gate["status"] == "repair_proposed"
        assert gate["summary"]["editionStatus"] == "degraded_coverage"
        assert gate["summary"]["headlineDeskCount"] == 3
        assert gate["summary"]["deepDossierCount"] == 3
        assert gate["summary"]["analysisReadySignalCount"] >= 2
        assert gate["summary"]["promotedSignalEventCount"] >= 2


def test_production_report_family_binds_synced_dossiers_and_receipts_every_output(
    tmp_path: Path,
) -> None:
    db = tmp_path / "run.sqlite"
    init_sqlite(db)
    project_root = tmp_path
    artifact_dir = (
        project_root
        / "artifacts"
        / "runs"
        / "2026-06-04"
        / "report_family_test"
    )
    (project_root / "config").mkdir()
    artifact_dir.mkdir(parents=True)
    output_products_src = Path.cwd() / "config" / "output-products.yaml"
    (project_root / "config" / "output-products.yaml").write_text(
        output_products_src.read_text(encoding="utf-8"),
        encoding="utf-8",
    )

    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute(
            """
            INSERT INTO runs (id, contract_id, status, started_at, artifact_dir)
            VALUES ('report_family_test', 'production-daily-research', 'running',
                    '2026-06-04T00:00:00Z', ?)
            """,
            (str(artifact_dir),),
        )
        conn.execute(
            """
            INSERT INTO analysis_runs
              (id, run_id, contract_id, status, selected_topics_json,
               started_at, finished_at, raw_json)
            VALUES ('analysis_report_family_test', 'report_family_test',
                    'production-daily-research', 'completed', '[]',
                    '2026-06-04T00:00:00Z', '2026-06-04T00:10:00Z',
                    '{"analysis_phase":"post_experiment"}')
            """
        )
        for index in range(20):
            topic_id = f"topic-production-{index:02d}"
            source_id = f"source-production-{index:02d}"
            event_id = f"norm-production-{index:02d}"
            conn.execute(
                """
                INSERT INTO research_topics
                  (id, title, status, priority, raw_json, created_at, updated_at)
                VALUES (?, ?, 'active', 'p1', '{}',
                        '2026-06-04T00:00:00Z', '2026-06-04T00:00:00Z')
                """,
                (topic_id, f"Production topic {index}"),
            )
            _insert_source(
                conn,
                source_id=source_id,
                name=f"Production source {index}",
                source_type="official_blog",
                platform="web",
            )
            _insert_signal(
                conn,
                source_id=source_id,
                raw_id=f"raw-production-{index:02d}",
                norm_id=event_id,
                candidate_id=f"candidate-production-{index:02d}",
                title=f"Concrete production research event {index}",
                summary="A grounded research event with a topic-bound analysis artifact.",
                url=f"https://example.com/production/{index}",
                topics=[topic_id],
                final_score=95.0 - index,
                score_status="accepted",
                fact_status="public_fact",
            )
            _insert_analysis_artifact(
                conn,
                topic_id=topic_id,
                source_event_ids=[event_id],
                source_url=f"https://example.com/production/{index}",
            )

        for index in range(3):
            conn.execute(
                """
                INSERT INTO research_dossiers
                  (id, slug, title, thesis, status, maturity, priority,
                   privacy_scope, primary_topic_id, version, created_at,
                   updated_at, raw_json)
                VALUES (?, ?, ?, ?, 'active', 'live_topic_sync', 'p0',
                        'private', ?, 1, ?, ?, ?)
                """,
                (
                    f"dossier-production-{index}",
                    f"dossier-production-{index}",
                    f"Production dossier {index}",
                    f"Investigate production topic {index}.",
                    f"topic-production-{index:02d}",
                    f"2026-06-04T00:0{index}:00Z",
                    f"2026-06-04T00:0{index}:00Z",
                    json.dumps(
                        {
                            "source_analysis_run_id": "analysis_report_family_test",
                            "sync_run_id": "report_family_test",
                        },
                        sort_keys=True,
                    ),
                ),
            )
        conn.commit()

        result = build_report_family(
            conn,
            run_id="report_family_test",
            artifact_dir=artifact_dir,
            project_root=project_root,
            products_path=project_root / "config" / "output-products.yaml",
            product_ids=(
                "ai_daily_brief_obsidian_private",
                "research_brief",
                "ai_daily_brief_en",
            ),
            analysis_run_id="analysis_report_family_test",
            expected_dossier_ids=(
                "dossier-production-0",
                "dossier-production-1",
                "dossier-production-2",
            ),
            expected_dossier_topic_mapping=tuple(
                (
                    f"dossier-production-{index}",
                    f"topic-production-{index:02d}",
                )
                for index in range(3)
            ),
        )
        stored_hashes = conn.execute(
            """
            SELECT uri, content_sha256, size_bytes
            FROM artifacts
            WHERE run_id='report_family_test'
              AND artifact_type IN ('markdown_report', 'html_report')
            ORDER BY uri
            """
        ).fetchall()

    assert result["status"] == "pass"
    assert result["headline_count"] == 20
    assert len(result["headline_ids"]) == 20
    assert result["dossier_count"] == 3
    assert result["dossier_ids"] == [
        "dossier-production-0",
        "dossier-production-1",
        "dossier-production-2",
    ]
    assert result["distinct_dossier_topic_count"] == 3
    assert result["dossier_receipt_binding"]["status"] == "pass"
    assert result["dossier_topic_mapping"] == [
        {
            "dossier_id": f"dossier-production-{index}",
            "topic_id": f"topic-production-{index:02d}",
            "headline_record_id": f"norm-production-{index:02d}",
        }
        for index in range(3)
    ]
    assert result["output_file_count"] == 6
    assert len(result["output_files"]) == 6
    for receipt in result["output_files"]:
        path = Path(receipt["path"])
        content = path.read_bytes()
        assert receipt["size_bytes"] == len(content)
        assert receipt["content_sha256"] == hashlib.sha256(content).hexdigest()
    assert len(stored_hashes) == 5
    for row in stored_hashes:
        content = Path(row["uri"]).read_bytes()
        assert row["size_bytes"] == len(content)
        assert row["content_sha256"] == hashlib.sha256(content).hexdigest()

    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("DELETE FROM research_dossiers")
        conn.commit()
        missing_mapping_result = build_report_family(
            conn,
            run_id="report_family_test",
            artifact_dir=artifact_dir,
            project_root=project_root,
            products_path=project_root / "config" / "output-products.yaml",
            product_ids=(
                "ai_daily_brief_obsidian_private",
                "research_brief",
                "ai_daily_brief_en",
            ),
            analysis_run_id="analysis_report_family_test",
            expected_dossier_ids=(
                "dossier-production-0",
                "dossier-production-1",
                "dossier-production-2",
            ),
            expected_dossier_topic_mapping=tuple(
                (
                    f"dossier-production-{index}",
                    f"topic-production-{index:02d}",
                )
                for index in range(3)
            ),
        )

    assert missing_mapping_result["status"] == "repair_proposed"
    assert missing_mapping_result["edition"]["status"] == "degraded_dossier_binding"
    assert missing_mapping_result["headline_count"] == 20
    assert missing_mapping_result["dossier_count"] == 0
    assert missing_mapping_result["dossier_ids"] == []
    assert missing_mapping_result["dossier_topic_mapping"] == []
    assert missing_mapping_result["dossier_receipt_binding"]["status"] == "mismatch"


def test_recent_signal_uses_record_local_graph_and_finance_context(tmp_path: Path) -> None:
    db = tmp_path / "run.sqlite"
    init_sqlite(db)
    project_root = tmp_path
    artifact_dir = project_root / "artifacts" / "runs" / "2026-06-04" / "report_family_test"
    (project_root / "config").mkdir()
    artifact_dir.mkdir(parents=True)
    output_products_src = Path.cwd() / "config" / "output-products.yaml"
    (project_root / "config" / "output-products.yaml").write_text(output_products_src.read_text(encoding="utf-8"), encoding="utf-8")

    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _insert_source(conn, source_id="src_paper", name="Paper Source", source_type="paper", platform="arxiv")
        _insert_signal(
            conn,
            source_id="src_paper",
            raw_id="raw_tts",
            norm_id="norm_tts",
            candidate_id="cand_tts",
            title="Style-captioned text-to-speech with cross-attention attribution",
            summary="A TTS paper studies whether token-level attribution can explain voice style and acoustic output.",
            url="https://arxiv.org/abs/2606.12345",
            topics=["topic_ai_for_science"],
            final_score=91.0,
            score_status="accepted",
            fact_status="candidate_signal",
        )
        _insert_analysis_artifact(
            conn,
            topic_id="topic_ai_for_science",
            source_event_ids=["norm_tts"],
            source_url="https://arxiv.org/abs/2606.12345",
            extra_artifact={
                "people_graph_notes": {
                    "summary": "40 graph/entity edges are attached to this broad topic.",
                    "edge_examples": [
                        "Fengxiang He --coauthor--> Vaishak Belle",
                        "Unrelated Lab --mentions--> Unrelated Paper",
                    ],
                },
                "finance_policy_links": {
                    "summary": "这个 topic 有 AI infra / finance 相关性，需要追 capex、股价和云合同。"
                },
                "record_insights": {
                    "norm_tts": {
                        "normalized_event_id": "norm_tts",
                        "title": "Style-captioned text-to-speech with cross-attention attribution",
                        "source_url": "https://arxiv.org/abs/2606.12345",
                        "source_document_reading": {
                            "document_count": 1,
                            "chunk_count": 1,
                            "primary_sources": [
                                {
                                    "document_id": "doc_tts",
                                    "title": "TTS paper",
                                    "source_url": "https://arxiv.org/abs/2606.12345",
                                }
                            ],
                            "key_claims": [
                                "The paper connects style-captioned text-to-speech prompts with cross-attention attribution to localize which words affect acoustic style."
                            ],
                            "evidence_excerpts": [],
                            "content_digest": "The record is about TTS controllability and attribution, not market catalysts.",
                        },
                        "domain_profile": {
                            "domain": "controllable speech generation interpretability",
                            "learning_prerequisites": ["text-to-speech", "cross-attention attribution"],
                        },
                        "mechanism_explanation": "The mechanism maps prompt tokens to acoustic changes through attribution traces, then tests whether edits improve style control.",
                        "research_problem_reframe": {
                            "research_question": "Can token-level attribution become a control surface for prompt-to-speech generation?",
                        },
                        "novelty_gap_map": {"gaps": ["Attribution is often shown visually without testing edit success."]},
                        "method_transfer_candidates": [
                            {
                                "target_domain": "multimodal agent debugging",
                                "how_to_try": "Transfer token-to-acoustic attribution into a prompt-to-action trace UI and measure whether edits improve failure localization.",
                                "first_metric": "debugging success rate and attribution-guided edit precision",
                            }
                        ],
                        "invention_hypotheses": [
                            {
                                "title": "Attribution-guided prompt edits improve TTS style control.",
                                "claim": "If attribution is causal enough, guided prompt edits should beat random token edits on style-control success.",
                            }
                        ],
                        "experiment_blueprints": [
                                {
                                    "tier": "smoke_test",
                                    "title": "TTS attribution edit smoke test",
                                    "dataset": "Style-captioned prompts and paired audio.",
                                    "minimal_experiment": "Compare attribution-guided prompt edits against random token edits on ten style-captioned TTS prompts.",
                                    "evaluation_metric": "edit success rate and attribution faithfulness",
                                    "falsification_criteria": "Attribution-guided edits do not outperform random token edits.",
                                }
                        ],
                        "personal_research_fit": {
                            "why_it_matters_for_user": "This gives a concrete way to turn interpretability signals into controllable-generation experiments for StudyOS audio or multimodal agent work.",
                            "study_path": ["cross-attention attribution", "TTS controllability metrics", "causal edit evaluation"],
                        },
                        "next_build_tasks": [
                            {"task_type": "build_fixture", "title": "Build a TTS attribution fixture"}
                        ],
                        "next_exploration_tasks": [
                            {
                                "query": "style captioned text to speech cross attention attribution causal edit evaluation code",
                                "rationale": "Find code, datasets, and negative results before treating attribution as a control surface.",
                            }
                        ],
                    }
                },
            },
        )
        conn.commit()

        result = build_report_family(
            conn,
            run_id="report_family_test",
            artifact_dir=artifact_dir,
            project_root=project_root,
            products_path=project_root / "config" / "output-products.yaml",
            product_ids=("ai_daily_brief_obsidian_private",),
        )

    text = (Path(result["report_dir"]) / "ai-daily-brief.obsidian-private.zh.md").read_text(encoding="utf-8")
    assert "Style-captioned text-to-speech" in text
    assert "Fengxiang He --coauthor--> Vaishak Belle" not in text
    assert "40 graph/entity edges" not in text
    assert "这个 topic 有 AI infra / finance 相关性" not in text
    assert "capex、股价和云合同" not in text
    assert "围绕 `Style-captioned text-to-speech with cross-attention attribution` 的人物关系还需要补证据" in text


def test_build_report_family_honors_explicit_runtime_report_root(tmp_path: Path) -> None:
    db = tmp_path / "run.sqlite"
    init_sqlite(db)
    project_root = tmp_path / "repo"
    runtime_root = tmp_path / "runtime"
    artifact_dir = runtime_root / "artifacts" / "runs" / "2026-06-04" / "runtime_report_root_test"
    runtime_report_root = runtime_root / "artifacts" / "reports"
    (project_root / "config").mkdir(parents=True)
    artifact_dir.mkdir(parents=True)
    output_products_src = Path.cwd() / "config" / "output-products.yaml"
    (project_root / "config" / "output-products.yaml").write_text(output_products_src.read_text(encoding="utf-8"), encoding="utf-8")

    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _insert_source(conn, source_id="src_runtime_research", name="Runtime Research", source_type="research_page", platform="web")
        _insert_signal(
            conn,
            source_id="src_runtime_research",
            raw_id="raw_runtime",
            norm_id="norm_runtime",
            candidate_id="cand_runtime",
            title="Runtime-owned report artifact",
            summary="A production report should be written under the runtime profile report root.",
            url="https://example.com/runtime-report-root",
            topics=["topic_research_workflow"],
            final_score=83.0,
            score_status="accepted",
            fact_status="candidate_signal",
        )
        _insert_analysis_artifact(
            conn,
            topic_id="topic_research_workflow",
            source_event_ids=["norm_runtime"],
            source_url="https://example.com/runtime-report-root",
        )
        conn.commit()

        result = build_report_family(
            conn,
            run_id="runtime_report_root_test",
            artifact_dir=artifact_dir,
            project_root=project_root,
            products_path=project_root / "config" / "output-products.yaml",
            product_ids=("ai_daily_brief_obsidian_private",),
            report_root=runtime_report_root,
        )

        artifact_row = conn.execute(
            """
            SELECT a.uri
            FROM report_outputs ro
            JOIN artifacts a ON a.id = ro.markdown_artifact_id
            WHERE ro.product_id = 'ai_daily_brief_obsidian_private'
            """
        ).fetchone()

    report_dir = Path(result["report_dir"])
    assert report_dir == runtime_report_root / "2026-06-04"
    assert (report_dir / "ai-daily-brief.obsidian-private.zh.md").exists()
    assert artifact_row is not None
    assert str(runtime_report_root) in artifact_row["uri"]
    assert not (project_root / "artifacts" / "reports" / "2026-06-04" / "ai-daily-brief.obsidian-private.zh.md").exists()


def test_private_daily_renders_chunk_grounded_paper_lineage_and_reproduction(tmp_path: Path) -> None:
    db = tmp_path / "run.sqlite"
    init_sqlite(db)
    project_root = tmp_path / "repo"
    artifact_dir = tmp_path / "artifacts" / "runs" / "2026-06-04" / "paper_chunk_daily"
    (project_root / "config").mkdir(parents=True)
    artifact_dir.mkdir(parents=True)
    output_products_src = Path.cwd() / "config" / "output-products.yaml"
    (project_root / "config" / "output-products.yaml").write_text(output_products_src.read_text(encoding="utf-8"), encoding="utf-8")

    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _insert_source(conn, source_id="src_paper", name="Paper Source", source_type="research_page", platform="web")
        _insert_signal(
            conn,
            source_id="src_paper",
            raw_id="raw_deontic",
            norm_id="norm_deontic",
            candidate_id="cand_deontic",
            title="Deontic Runtime for AI Agent Tool Use",
            summary="A paper proposes deontic runtime policies for tool-using AI agents.",
            url="https://example.org/papers/deontic-runtime",
            topics=["topic_agent_runtime"],
            final_score=91.0,
            score_status="accepted",
            fact_status="candidate_signal",
        )
        _insert_analysis_artifact(
            conn,
            topic_id="topic_agent_runtime",
            source_event_ids=["norm_deontic"],
            source_url="https://example.org/papers/deontic-runtime",
            extra_artifact={
                "source_links": [
                    {
                        "title": "Deontic runtime paper",
                        "url": "https://example.org/papers/deontic-runtime",
                        "layer": "fact",
                        "privacy_level": "public",
                    },
                    {
                        "title": "Minimal deontic runtime fixture repo",
                        "url": "https://github.com/example/deontic-runtime-fixture",
                        "layer": "fact",
                        "privacy_level": "public",
                    },
                ],
                "paper_lineage": {
                    "lineage_summary": (
                        "Agent runtime has paper full-text chunks that should be traced into prior work, benchmarks, "
                        "and follow-up code. Chunk evidence starts from: The paper introduces a deontic runtime policy layer for AI agents."
                    ),
                    "source_document_chunks": [
                        {
                            "document_id": "doc_deontic",
                            "chunk_id": "chunk_deontic_0",
                            "source_url": "https://example.org/papers/deontic-runtime",
                            "excerpt": (
                                "The paper introduces a deontic runtime policy layer for AI agents. "
                                "It models permissions, prohibitions, obligations, audit trails, and conflict resolution for tool invocation."
                            ),
                        }
                    ],
                },
                "reproduction_plan": {
                    "dataset": "agent tool invocation policy fixture",
                    "baseline": "plain access control; prompt-only policy checker",
                    "code_availability": "build a minimal local policy runtime fixture",
                    "compute_estimate": "laptop-scale",
                    "minimal_experiment": "compare deontic runtime enforcement against access-control baseline on tool invocation tasks",
                    "evaluation_metric": "violation rate; false block rate; policy conflict recovery",
                },
            },
        )
        conn.commit()

        result = build_report_family(
            conn,
            run_id="report_family_test",
            artifact_dir=artifact_dir,
            project_root=project_root,
            products_path=project_root / "config" / "output-products.yaml",
            product_ids=("ai_daily_brief_obsidian_private",),
        )

    text = (Path(result["report_dir"]) / "ai-daily-brief.obsidian-private.zh.md").read_text(encoding="utf-8")
    assert "从论文全文 chunk 读到的可核查线索" in text
    assert "deontic runtime policy layer" in text
    assert "tool invocation" in text
    assert "baseline / 对照组：plain access control; prompt-only policy checker" in text
    assert "评估指标：" in text
    source_index = text.split("## Source Index", 1)[1]
    assert "Minimal deontic runtime fixture repo" in source_index
    assert "https://github.com/example/deontic-runtime-fixture" in source_index


def test_report_family_does_not_leak_topic_level_paper_chunks_into_an_unbound_record(tmp_path: Path) -> None:
    db = tmp_path / "run.sqlite"
    init_sqlite(db)
    project_root = tmp_path
    artifact_dir = project_root / "artifacts" / "runs" / "2026-06-04" / "report_family_test"
    artifact_dir.mkdir(parents=True)
    (project_root / "config").mkdir()
    output_products_src = Path.cwd() / "config" / "output-products.yaml"
    (project_root / "config" / "output-products.yaml").write_text(
        output_products_src.read_text(encoding="utf-8"),
        encoding="utf-8",
    )

    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _insert_source(
            conn,
            source_id="src_openai_collaborator",
            name="OpenAI Research",
            source_type="research_page",
            platform="web",
        )
        _insert_signal(
            conn,
            source_id="src_openai_collaborator",
            raw_id="raw_collaborator",
            norm_id="norm_collaborator",
            candidate_id="cand_collaborator",
            title="AI as a Scientific Collaborator",
            summary="A report about AI-assisted scientific workflows.",
            url="https://openai.com/research/ai-scientific-collaborator",
            topics=["topic_ai_for_science"],
            final_score=94.0,
            score_status="accepted",
            fact_status="candidate_signal",
        )
        _insert_analysis_artifact(
            conn,
            topic_id="topic_ai_for_science",
            source_event_ids=["norm_collaborator", "norm_unrelated_mammography"],
            source_url="https://openai.com/research/ai-scientific-collaborator",
            extra_artifact={
                "paper_lineage": {
                    "lineage_summary": "Topic-level paper lineage also contains an unrelated medical-imaging paper.",
                    "source_document_chunks": [
                        {
                            "document_id": "doc_mammography",
                            "chunk_id": "chunk_mammography_0",
                            "source_url": "https://arxiv.org/abs/2607.26043",
                            "title": "Re-thinking Mammography Transfer Learning",
                            "excerpt": "UNRELATED_DITL_CHUNK must not appear in the OpenAI record card.",
                        }
                    ],
                }
            },
        )
        conn.commit()

        result = build_report_family(
            conn,
            run_id="report_family_test",
            artifact_dir=artifact_dir,
            project_root=project_root,
            products_path=project_root / "config" / "output-products.yaml",
            product_ids=("ai_daily_brief_obsidian_private",),
        )

    text = (Path(result["report_dir"]) / "ai-daily-brief.obsidian-private.zh.md").read_text(encoding="utf-8")
    collaborator_card = text.split("### 1. AI as a Scientific Collaborator", 1)[1].split("## Watchlist", 1)[0]
    assert "UNRELATED_DITL_CHUNK" not in collaborator_card
    assert "Re-thinking Mammography Transfer Learning" not in collaborator_card


def test_private_daily_translates_internal_quality_blockers_for_readers(tmp_path: Path) -> None:
    db = tmp_path / "run.sqlite"
    init_sqlite(db)
    project_root = tmp_path
    artifact_dir = project_root / "artifacts" / "runs" / "2026-06-04" / "report_family_test"
    artifact_dir.mkdir(parents=True)
    (project_root / "config").mkdir()
    output_products_src = Path.cwd() / "config" / "output-products.yaml"
    (project_root / "config" / "output-products.yaml").write_text(
        output_products_src.read_text(encoding="utf-8"),
        encoding="utf-8",
    )

    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _insert_source(conn, source_id="src_quality", name="Research Lab", source_type="research_page", platform="web")
        _insert_signal(
            conn,
            source_id="src_quality",
            raw_id="raw_quality",
            norm_id="norm_quality",
            candidate_id="cand_quality",
            title="A grounded research update",
            summary="A grounded source whose experiment has not closed yet.",
            url="https://example.org/research/update",
            topics=["topic_research_workflow"],
            final_score=92.0,
            score_status="accepted",
            fact_status="candidate_signal",
        )
        _insert_analysis_artifact(
            conn,
            topic_id="topic_research_workflow",
            source_event_ids=["norm_quality"],
            source_url="https://example.org/research/update",
            extra_artifact={
                "qa_findings": {
                    "blockers": [
                        "expert_lens_depth_below_9_5",
                        "quantitative-efficacy: no measured result was produced by this run",
                        "external-result-URL: no experiment record supplies an external result URL",
                    ]
                },
                "reproduction_plan": {
                    "dataset": "A small source-grounded fixture.",
                    "baseline": "reproduce the simplest baseline or control condition mentioned by the paper",
                    "minimal_experiment": "Run one bounded comparison.",
                    "evaluation_metric": "error rate",
                },
            },
        )
        conn.commit()

        result = build_report_family(
            conn,
            run_id="report_family_test",
            artifact_dir=artifact_dir,
            project_root=project_root,
            products_path=project_root / "config" / "output-products.yaml",
            product_ids=("ai_daily_brief_obsidian_private",),
        )

    text = (Path(result["report_dir"]) / "ai-daily-brief.obsidian-private.zh.md").read_text(encoding="utf-8")
    assert "#### 验证状态与待补证据" in text
    assert "尚无本轮实测结果" in text
    assert "尚无本轮实验结果链接" in text
    assert "expert_lens_depth_below_9_5" not in text
    assert "quantitative-efficacy:" not in text
    assert "external-result-URL:" not in text
    assert "reproduce the simplest baseline" not in text
    assert "尚未从当前原文片段识别出明确 baseline" in text


def test_report_family_gates_items_without_analysis_artifact(tmp_path: Path) -> None:
    db = tmp_path / "run.sqlite"
    init_sqlite(db)
    project_root = tmp_path
    (project_root / "config").mkdir()
    (project_root / "artifacts" / "runs" / "2026-06-04" / "report_family_test").mkdir(parents=True)
    output_products_src = Path.cwd() / "config" / "output-products.yaml"
    (project_root / "config" / "output-products.yaml").write_text(output_products_src.read_text(encoding="utf-8"), encoding="utf-8")

    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _insert_source(conn, source_id="src_openai_research", name="OpenAI Research", source_type="research_page", platform="web")
        _insert_signal(
            conn,
            source_id="src_openai_research",
            raw_id="raw_research",
            norm_id="norm_research",
            candidate_id="cand_research",
            title="Shallow research item",
            summary="This item has source evidence but no analysis artifact yet.",
            url="https://openai.com/research/shallow",
            topics=["topic_ai_for_science"],
            final_score=88.0,
            score_status="accepted",
            fact_status="candidate_signal",
        )
        conn.commit()

        result = build_report_family(
            conn,
            run_id="report_family_test",
            artifact_dir=project_root / "artifacts" / "runs" / "2026-06-04" / "report_family_test",
            project_root=project_root,
            products_path=project_root / "config" / "output-products.yaml",
            product_ids=("ai_daily_brief_obsidian_private",),
        )
        task_row = conn.execute(
            """
            SELECT task_type, status, priority, privacy_scope, query, task_json
            FROM exploration_tasks
            WHERE topic_id = 'topic_ai_for_science'
            """
        ).fetchone()
        gate = json.loads(
            (project_root / "artifacts" / "runs" / "2026-06-04" / "report_family_test" / "report-promotion-gate.json")
            .read_text(encoding="utf-8")
        )

    obsidian_note = Path(result["report_dir"]) / "ai-daily-brief.obsidian-private.zh.md"
    text = obsidian_note.read_text(encoding="utf-8")
    assert "正式深挖" in text
    assert "Shallow research item" in text
    assert "#### 技术 / 论文 / 机制讲解" not in text
    assert task_row is not None
    assert task_row["task_type"] == "record_insight_repair"
    assert task_row["status"] == "queued"
    assert task_row["priority"] == "p0"
    assert task_row["privacy_scope"] == "public"
    assert "Shallow research item" in task_row["query"]
    task_payload = json.loads(task_row["task_json"])
    assert task_payload["reason"] == "no_analysis_artifact"
    assert task_payload["generated_by"] == "daily_heavy_record_insight"
    assert task_payload["source_record"]["normalized_event_id"] == "norm_research"
    schedule = schedule_exploration_backlog(
        sqlite3.connect(db),
        run_id="next_daily_heavy_run",
        artifact_dir=project_root / "artifacts" / "runs" / "2026-06-04" / "report_family_test",
        budget_points=4,
        limit=10,
        execute_private=False,
        generated_by="daily_heavy_record_insight",
    )
    assert schedule["queued_count"] == 1
    assert schedule["queued"][0]["task_type"] == "record_insight_repair"
    assert gate["summary"]["gatedWatchlistRepairTaskCount"] == 1
    assert gate["summary"]["repairTaskCount"] == 1
    assert gate["repairExecutionPlan"]["recordInsightRepairCount"] == 1
    assert "exploration.execute generated_by=daily_heavy_record_insight" in gate["repairExecutionPlan"]["nextContractSteps"]
    assert set(gate["repairExecutionPlan"]["credentialReadiness"]) == {"cpa", "openai", "gemini", "brave"}


def test_report_family_gates_shallow_pass_artifact(tmp_path: Path) -> None:
    db = tmp_path / "run.sqlite"
    init_sqlite(db)
    project_root = tmp_path
    artifact_dir = project_root / "artifacts" / "runs" / "2026-06-04" / "report_family_test"
    (project_root / "config").mkdir()
    artifact_dir.mkdir(parents=True)
    output_products_src = Path.cwd() / "config" / "output-products.yaml"
    (project_root / "config" / "output-products.yaml").write_text(output_products_src.read_text(encoding="utf-8"), encoding="utf-8")

    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _insert_source(conn, source_id="src_shallow_pass", name="Shallow Pass", source_type="research_page", platform="web")
        _insert_signal(
            conn,
            source_id="src_shallow_pass",
            raw_id="raw_shallow_pass",
            norm_id="norm_shallow_pass",
            candidate_id="cand_shallow_pass",
            title="Shallow pass artifact should not render",
            summary="This signal has a pass status but no real research invention content.",
            url="https://example.com/shallow-pass",
            topics=["topic_research_workflow"],
            final_score=90.0,
            score_status="accepted",
            fact_status="candidate_signal",
        )
        _insert_analysis_artifact(
            conn,
            topic_id="topic_research_workflow",
            source_event_ids=["norm_shallow_pass"],
            source_url="https://example.com/shallow-pass",
            status="pass",
        )
        shallow_artifact = {
            "topic_id": "topic_research_workflow",
            "topic_title": "Research Workflow",
            "source_links": [{"title": "Shallow source", "url": "https://example.com/shallow-pass"}],
            "source_document_context": {
                "chunk_count": 1,
                "chunks": [{"chunk_id": "chunk_1", "excerpt": "A short source chunk exists."}],
            },
            "mechanism_explanation": "Too short.",
            "research_problem_reframe": {"research_question": ""},
            "invention_hypotheses": [],
            "experiment_blueprints": [],
        }
        conn.execute(
            """
            UPDATE analysis_artifacts
            SET artifact_json = ?, quality_json = json_set(quality_json, '$.status', 'pass', '$.weighted_score', 0.95, '$.blockers', json_array())
            WHERE topic_id = 'topic_research_workflow'
            """,
            (json.dumps(shallow_artifact, ensure_ascii=False, sort_keys=True),),
        )
        conn.commit()

        result = build_report_family(
            conn,
            run_id="report_family_test",
            artifact_dir=artifact_dir,
            project_root=project_root,
            products_path=project_root / "config" / "output-products.yaml",
            product_ids=("ai_daily_brief_obsidian_private",),
        )
        task_row = conn.execute(
            """
            SELECT task_type, status, priority, query, task_json
            FROM exploration_tasks
            WHERE topic_id = 'topic_research_workflow'
            """
        ).fetchone()
        gate = json.loads((artifact_dir / "report-promotion-gate.json").read_text(encoding="utf-8"))

    note = Path(result["report_dir"]) / "ai-daily-brief.obsidian-private.zh.md"
    text = note.read_text(encoding="utf-8")
    assert "Shallow pass artifact should not render" in text
    assert "#### 技术 / 论文 / 机制讲解" not in text
    assert task_row is not None
    assert task_row["task_type"] == "report_quality_repair"
    assert task_row["status"] == "queued"
    assert task_row["priority"] == "p0"
    payload = json.loads(task_row["task_json"])
    assert payload["reason"] == "analysis_not_renderable"
    assert gate["status"] == "repair_proposed"
    assert gate["summary"]["analysisReadySignalCount"] == 0
    assert gate["summary"]["gatedWatchlistRepairTaskCount"] == 1


def test_report_family_gates_deep_topic_artifact_without_record_insight(tmp_path: Path) -> None:
    db = tmp_path / "run.sqlite"
    init_sqlite(db)
    project_root = tmp_path
    artifact_dir = project_root / "artifacts" / "runs" / "2026-06-04" / "report_family_test"
    (project_root / "config").mkdir()
    artifact_dir.mkdir(parents=True)
    output_products_src = Path.cwd() / "config" / "output-products.yaml"
    (project_root / "config" / "output-products.yaml").write_text(output_products_src.read_text(encoding="utf-8"), encoding="utf-8")

    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _insert_source(conn, source_id="src_deep_topic", name="Deep Topic Source", source_type="research_page", platform="web")
        _insert_signal(
            conn,
            source_id="src_deep_topic",
            raw_id="raw_deep_topic",
            norm_id="norm_deep_topic",
            candidate_id="cand_deep_topic",
            title="Deep topic but record was never reread",
            summary="The topic artifact is rich, but this exact record lacks record-local analysis.",
            url="https://example.com/deep-topic-no-record-insight",
            topics=["topic_research_workflow"],
            final_score=93.0,
            score_status="accepted",
            fact_status="candidate_signal",
        )
        _insert_analysis_artifact(
            conn,
            topic_id="topic_research_workflow",
            source_event_ids=["norm_deep_topic"],
            source_url="https://example.com/deep-topic-no-record-insight",
            status="pass",
            extra_artifact={"record_insights": {}},
        )
        conn.commit()

        result = build_report_family(
            conn,
            run_id="report_family_test",
            artifact_dir=artifact_dir,
            project_root=project_root,
            products_path=project_root / "config" / "output-products.yaml",
            product_ids=("ai_daily_brief_obsidian_private",),
        )
        task_row = conn.execute(
            """
            SELECT task_type, status, priority, query, task_json
            FROM exploration_tasks
            WHERE topic_id = 'topic_research_workflow'
            """
        ).fetchone()
        gate = json.loads((artifact_dir / "report-promotion-gate.json").read_text(encoding="utf-8"))

    note = Path(result["report_dir"]) / "ai-daily-brief.obsidian-private.zh.md"
    text = note.read_text(encoding="utf-8")
    assert "Deep topic but record was never reread" in text
    assert "#### 技术 / 论文 / 机制讲解" not in text
    assert task_row is not None
    assert task_row["task_type"] == "record_insight_repair"
    assert task_row["status"] == "queued"
    assert task_row["priority"] == "p0"
    payload = json.loads(task_row["task_json"])
    assert payload["reason"] == "missing_record_specific_analysis"
    assert payload["generated_by"] == "daily_heavy_record_insight"
    assert payload["origin_run_id"] == "report_family_test"
    assert payload["origin_gate"] == "report-promotion-gate-v1"
    assert "create record_insights" in " ".join(payload["success_criteria"])
    schedule = schedule_exploration_backlog(
        sqlite3.connect(db),
        run_id="next_daily_heavy_run",
        artifact_dir=artifact_dir,
        budget_points=4,
        limit=10,
        execute_private=False,
        generated_by="daily_heavy_record_insight",
    )
    assert schedule["queued_count"] == 1
    assert schedule["queued"][0]["task_type"] == "record_insight_repair"
    assert gate["status"] == "repair_proposed"
    assert gate["summary"]["analysisReadySignalCount"] == 0
    assert gate["summary"]["gatedWatchlistRepairTaskCount"] == 1


def test_report_family_rejects_record_insight_with_nonmatching_chunks(tmp_path: Path) -> None:
    db = tmp_path / "run.sqlite"
    init_sqlite(db)
    project_root = tmp_path
    artifact_dir = project_root / "artifacts" / "runs" / "2026-06-04" / "wrong_record_chunk_report_run"
    (project_root / "config").mkdir()
    artifact_dir.mkdir(parents=True)
    output_products_src = Path.cwd() / "config" / "output-products.yaml"
    (project_root / "config" / "output-products.yaml").write_text(output_products_src.read_text(encoding="utf-8"), encoding="utf-8")

    record_url = "https://example.com/actual-record"
    wrong_url = "https://example.com/neighbor-record"
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _insert_source(conn, source_id="src_fixture", name="Fixture Source", source_type="research_page", platform="web")
        _insert_signal(
            conn,
            source_id="src_fixture",
            raw_id="raw_actual",
            norm_id="norm_actual",
            candidate_id="cand_actual",
            title="Actual Record That Needs Its Own Chunks",
            summary="This record should not borrow a neighboring source reading.",
            url=record_url,
            topics=["topic_ai_for_science"],
            final_score=90.0,
            score_status="accepted",
            fact_status="candidate_signal",
        )
        _insert_analysis_artifact(
            conn,
            topic_id="topic_ai_for_science",
            source_event_ids=["norm_actual"],
            source_url=wrong_url,
            chunk_sources=[("Neighbor Record", wrong_url)],
            extra_artifact={
                "record_insights": {
                    "norm_actual": {
                        "normalized_event_id": "norm_actual",
                        "title": "Actual Record That Needs Its Own Chunks",
                        "source_url": record_url,
                        "source_document_reading": {
                            "document_count": 1,
                            "chunk_count": 1,
                            "primary_sources": [
                                {"document_id": "doc_wrong", "title": "Neighbor Record", "source_url": wrong_url}
                            ],
                            "key_claims": [
                                "This neighboring source has enough text, but it is not the actual record source."
                            ],
                            "evidence_excerpts": [
                                {
                                    "title": "Neighbor Record",
                                    "source_url": wrong_url,
                                    "excerpt": "A long neighboring excerpt that should not satisfy record-local grounding.",
                                }
                            ],
                            "content_digest": "Wrong-source digest.",
                        },
                        "mechanism_explanation": (
                            "This mechanism is long enough to pass a shallow text check, but it is not grounded in the record URL."
                        ),
                        "research_problem_reframe": {
                            "research_question": "Can record-local grounding prevent neighboring source leakage in deep reports?"
                        },
                        "invention_hypotheses": [{"title": "Wrong chunks can look substantive."}],
                        "experiment_blueprints": [
                            {
                                "title": "Wrong-source leakage smoke test",
                                "tier": "smoke_test",
                                "evaluation_metric": "record URL match rate",
                                "minimal_experiment": "Try to render with nonmatching chunks and expect the gate to stop it.",
                            }
                        ],
                    }
                }
            },
        )
        conn.commit()

        result = build_report_family(
            conn,
            run_id="report_family_test",
            artifact_dir=artifact_dir,
            project_root=project_root,
            products_path=project_root / "config" / "output-products.yaml",
            product_ids=("ai_daily_brief_obsidian_private",),
        )
        task_row = conn.execute(
            "SELECT task_type, task_json FROM exploration_tasks WHERE topic_id = 'topic_ai_for_science'"
        ).fetchone()

    text = (Path(result["report_dir"]) / "ai-daily-brief.obsidian-private.zh.md").read_text(encoding="utf-8")
    assert "Actual Record That Needs Its Own Chunks" in text
    assert "#### 技术 / 论文 / 机制讲解" not in text
    assert task_row is not None
    assert task_row["task_type"] == "record_insight_repair"
    payload = json.loads(task_row["task_json"])
    assert "missing_record_source_chunk_reading" in payload["reason"]


def test_report_family_rejects_record_insight_with_low_information_matching_chunk(tmp_path: Path) -> None:
    db = tmp_path / "run.sqlite"
    init_sqlite(db)
    project_root = tmp_path
    artifact_dir = project_root / "artifacts" / "runs" / "2026-06-04" / "low_info_record_chunk_report_run"
    (project_root / "config").mkdir()
    artifact_dir.mkdir(parents=True)
    output_products_src = Path.cwd() / "config" / "output-products.yaml"
    (project_root / "config" / "output-products.yaml").write_text(output_products_src.read_text(encoding="utf-8"), encoding="utf-8")

    record_url = "https://example.com/actual-record"
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _insert_source(conn, source_id="src_fixture", name="Fixture Source", source_type="research_page", platform="web")
        _insert_signal(
            conn,
            source_id="src_fixture",
            raw_id="raw_actual",
            norm_id="norm_actual",
            candidate_id="cand_actual",
            title="Actual Record With README Chunk",
            summary="This record should not be grounded by a matching README chunk.",
            url=record_url,
            topics=["topic_ai_for_science"],
            final_score=90.0,
            score_status="accepted",
            fact_status="candidate_signal",
        )
        _insert_analysis_artifact(
            conn,
            topic_id="topic_ai_for_science",
            source_event_ids=["norm_actual"],
            source_url=record_url,
            chunk_sources=[("Actual Record With README Chunk", record_url)],
            extra_artifact={
                "record_insights": {
                    "norm_actual": {
                        "normalized_event_id": "norm_actual",
                        "title": "Actual Record With README Chunk",
                        "source_url": record_url,
                        "source_document_reading": {
                            "document_count": 1,
                            "chunk_count": 1,
                            "primary_sources": [
                                {"document_id": "doc_readme", "title": "Actual Record With README Chunk", "source_url": record_url}
                            ],
                            "key_claims": ["README installation instructions are not enough evidence for research analysis."],
                            "evidence_excerpts": [
                                {
                                    "title": "Actual Record With README Chunk",
                                    "source_url": record_url,
                                    "excerpt": "README. Installation. pip install demo-package. Usage. Run demo --help.",
                                }
                            ],
                            "content_digest": "README-only digest.",
                        },
                        "mechanism_explanation": (
                            "This paragraph is long enough to pass a shallow mechanism length check, but the underlying "
                            "source chunk is only README installation boilerplate and should not ground the report."
                        ),
                        "research_problem_reframe": {
                            "research_question": "Can low-information chunk metadata prevent README-like source leakage in deep reports?"
                        },
                        "novelty_gap_map": {"gaps": ["Chunk quality is often confused with chunk presence."]},
                        "method_transfer_candidates": [{"method": "content-quality gate", "how_to_try": "Reject README chunks."}],
                        "personal_research_fit": {"build_path": ["Add chunk quality metadata."]},
                        "next_exploration_tasks": [{"title": "Fetch original article body"}],
                        "invention_hypotheses": [{"title": "Quality metadata improves report grounding."}],
                        "experiment_blueprints": [
                            {
                                "title": "README leakage test",
                                "tier": "smoke_test",
                                "evaluation_metric": "low-information chunk rejection rate",
                                "minimal_experiment": "Try to render with low-information matching chunks and expect the gate to stop it.",
                            }
                        ],
                    }
                },
                "source_document_context": {
                    "chunk_count": 1,
                    "chunks": [
                        {
                            "document_id": "doc_readme",
                            "chunk_id": "chunk_readme",
                            "title": "Actual Record With README Chunk",
                            "source_url": record_url,
                            "excerpt": "README. Installation. pip install demo-package. Usage. Run demo --help.",
                            "content_quality": {
                                "status": "low_information",
                                "reason": "boilerplate_or_readme",
                                "score": 0.18,
                            },
                        }
                    ],
                },
            },
        )
        conn.commit()

        result = build_report_family(
            conn,
            run_id="report_family_test",
            artifact_dir=artifact_dir,
            project_root=project_root,
            products_path=project_root / "config" / "output-products.yaml",
            product_ids=("ai_daily_brief_obsidian_private",),
        )
        task_row = conn.execute(
            "SELECT task_type, task_json FROM exploration_tasks WHERE topic_id = 'topic_ai_for_science'"
        ).fetchone()

    text = (Path(result["report_dir"]) / "ai-daily-brief.obsidian-private.zh.md").read_text(encoding="utf-8")
    assert "#### 技术 / 论文 / 机制讲解" not in text
    assert "pip install demo-package" not in text
    assert task_row is not None
    assert task_row["task_type"] == "source_document_backfill"
    payload = json.loads(task_row["task_json"])
    assert payload["reason"] == "low_information_or_title_only_source_chunks"
    assert "source_documents" in payload["required_evidence"]


def test_report_family_gates_title_only_record_even_with_topic_artifact(tmp_path: Path) -> None:
    db = tmp_path / "run.sqlite"
    init_sqlite(db)
    project_root = tmp_path
    artifact_dir = project_root / "artifacts" / "runs" / "2026-06-04" / "title_only_record_report_run"
    (project_root / "config").mkdir()
    artifact_dir.mkdir(parents=True)
    output_products_src = Path.cwd() / "config" / "output-products.yaml"
    (project_root / "config" / "output-products.yaml").write_text(output_products_src.read_text(encoding="utf-8"), encoding="utf-8")

    title = "Glasswing Initial Update"
    url = "https://example.com/glasswing-initial-update"
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _insert_source(conn, source_id="src_fixture", name="Fixture Source", source_type="research_page", platform="web")
        _insert_signal(
            conn,
            source_id="src_fixture",
            raw_id="raw_title_only",
            norm_id="norm_title_only",
            candidate_id="cand_title_only",
            title=title,
            summary=title,
            url=url,
            topics=["topic_safety_runtime"],
            final_score=88.0,
            score_status="accepted",
            fact_status="candidate_signal",
        )
        _insert_analysis_artifact(
            conn,
            topic_id="topic_safety_runtime",
            source_event_ids=["norm_title_only"],
            source_url=url,
            chunk_sources=[(title, url)],
            extra_artifact={
                "source_document_context": {
                    "chunk_count": 1,
                    "chunks": [
                        {
                            "document_id": "doc_title_only",
                            "chunk_id": "chunk_title_only",
                            "title": title,
                            "source_url": url,
                            "excerpt": title,
                        }
                    ],
                },
                "record_insights": {
                    "norm_title_only": {
                        "normalized_event_id": "norm_title_only",
                        "title": title,
                        "source_url": url,
                        "source_document_reading": {
                            "document_count": 1,
                            "chunk_count": 1,
                            "primary_sources": [{"document_id": "doc_title_only", "title": title, "source_url": url}],
                            "key_claims": [title],
                            "evidence_excerpts": [{"title": title, "source_url": url, "excerpt": title}],
                            "content_digest": title,
                        },
                        "mechanism_explanation": (
                            "This paragraph is deliberately long enough to pass a shallow length check, but it is not "
                            "grounded in actual article content because the only available source text is the title."
                        ),
                        "research_problem_reframe": {
                            "research_question": "Can a title-only source record be prevented from entering the formal daily report?"
                        },
                        "novelty_gap_map": {"gaps": ["Title-only source records lack mechanisms, evidence, and falsifiable claims."]},
                        "method_transfer_candidates": [
                            {
                                "target_domain": "report quality gate",
                                "how_to_try": "Require non-title source chunks before allowing a formal research card.",
                            }
                        ],
                        "personal_research_fit": {"build_path": ["Fetch original article body before analysis."]},
                        "next_exploration_tasks": [
                            {
                                "query": "Glasswing Initial Update original article full text",
                                "rationale": "Find the actual article body before writing analysis.",
                            }
                        ],
                        "invention_hypotheses": [{"title": "Title-only cards create false depth."}],
                        "experiment_blueprints": [
                            {
                                "title": "Title-only gate smoke test",
                                "tier": "smoke_test",
                                "evaluation_metric": "title-only rejection rate",
                                "minimal_experiment": "Try to render a title-only source and expect the gate to stop it.",
                            }
                        ],
                    }
                },
            },
        )
        conn.commit()

        result = build_report_family(
            conn,
            run_id="report_family_test",
            artifact_dir=artifact_dir,
            project_root=project_root,
            products_path=project_root / "config" / "output-products.yaml",
            product_ids=("ai_daily_brief_obsidian_private",),
        )
        task_row = conn.execute(
            "SELECT task_type, task_json FROM exploration_tasks WHERE topic_id = 'topic_safety_runtime'"
        ).fetchone()

    text = (Path(result["report_dir"]) / "ai-daily-brief.obsidian-private.zh.md").read_text(encoding="utf-8")
    recent = text.split("## Recent Signals", 1)[1].split("## Topic Timelines", 1)[0]
    assert title not in recent
    assert task_row is not None
    assert task_row["task_type"] == "source_document_backfill"
    payload = json.loads(task_row["task_json"])
    assert payload["reason"] == "low_information_or_title_only_source_chunks"
    assert "source_documents" in payload["required_evidence"]


def test_report_family_rejects_deterministic_record_insight_fallback(tmp_path: Path) -> None:
    db = tmp_path / "run.sqlite"
    init_sqlite(db)
    project_root = tmp_path
    artifact_dir = project_root / "artifacts" / "runs" / "2026-06-04" / "deterministic_fallback_report_run"
    (project_root / "config").mkdir()
    artifact_dir.mkdir(parents=True)
    output_products_src = Path.cwd() / "config" / "output-products.yaml"
    (project_root / "config" / "output-products.yaml").write_text(output_products_src.read_text(encoding="utf-8"), encoding="utf-8")

    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _insert_source(conn, source_id="src_fallback", name="Fallback Source", source_type="research_page", platform="web")
        _insert_signal(
            conn,
            source_id="src_fallback",
            raw_id="raw_fallback",
            norm_id="norm_fallback",
            candidate_id="cand_fallback",
            title="Deterministic fallback should not become a formal card",
            summary="A structurally complete fallback still needs live AI critic/refinement.",
            url="https://example.com/deterministic-fallback",
            topics=["topic_research_workflow"],
            final_score=91.0,
            score_status="accepted",
            fact_status="candidate_signal",
        )
        _insert_analysis_artifact(
            conn,
            topic_id="topic_research_workflow",
            source_event_ids=["norm_fallback"],
            source_url="https://example.com/deterministic-fallback",
            status="pass",
        )
        row = conn.execute("SELECT id, artifact_json FROM analysis_artifacts WHERE topic_id='topic_research_workflow'").fetchone()
        artifact = json.loads(row["artifact_json"])
        artifact["record_insights"]["norm_fallback"]["_generation"] = {
            "source": "deterministic_record_insight_fallback",
            "status": "candidate_only",
            "reason": "Generated without live critic.",
        }
        conn.execute("UPDATE analysis_artifacts SET artifact_json=? WHERE id=?", (json.dumps(artifact, ensure_ascii=False), row["id"]))
        conn.commit()

        result = build_report_family(
            conn,
            run_id="report_family_test",
            artifact_dir=artifact_dir,
            project_root=project_root,
            products_path=project_root / "config" / "output-products.yaml",
            product_ids=("ai_daily_brief_obsidian_private",),
        )
        task_row = conn.execute(
            "SELECT task_type, task_json FROM exploration_tasks WHERE topic_id = 'topic_research_workflow'"
        ).fetchone()

    text = (Path(result["report_dir"]) / "ai-daily-brief.obsidian-private.zh.md").read_text(encoding="utf-8")
    assert "Deterministic fallback should not become a formal card" in text
    assert "#### 技术 / 论文 / 机制讲解" not in text
    assert task_row is not None
    assert task_row["task_type"] == "record_insight_repair"
    payload = json.loads(task_row["task_json"])
    assert "record_insight_deterministic_record_insight_fallback" in payload["reason"]


def test_report_family_rejects_internal_placeholder_record_insight(tmp_path: Path) -> None:
    db = tmp_path / "run.sqlite"
    init_sqlite(db)
    project_root = tmp_path
    artifact_dir = project_root / "artifacts" / "runs" / "2026-06-04" / "placeholder_record_insight_report_run"
    (project_root / "config").mkdir()
    artifact_dir.mkdir(parents=True)
    output_products_src = Path.cwd() / "config" / "output-products.yaml"
    (project_root / "config" / "output-products.yaml").write_text(output_products_src.read_text(encoding="utf-8"), encoding="utf-8")

    record_url = "https://example.com/internal-placeholder"
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _insert_source(conn, source_id="src_placeholder", name="Placeholder Source", source_type="research_page", platform="web")
        _insert_signal(
            conn,
            source_id="src_placeholder",
            raw_id="raw_placeholder",
            norm_id="norm_placeholder",
            candidate_id="cand_placeholder",
            title="Internal placeholder analysis should stay out of formal daily cards",
            summary="Structurally complete but non-reader-facing repair text must not pass the report gate.",
            url=record_url,
            topics=["topic_research_workflow"],
            final_score=92.0,
            score_status="accepted",
            fact_status="candidate_signal",
        )
        _insert_analysis_artifact(
            conn,
            topic_id="topic_research_workflow",
            source_event_ids=["norm_placeholder"],
            source_url=record_url,
            status="pass",
            extra_artifact={
                "record_insights": {
                    "norm_placeholder": {
                        "normalized_event_id": "norm_placeholder",
                        "title": "Internal placeholder analysis should stay out of formal daily cards",
                        "source_url": record_url,
                        "source_document_reading": {
                            "document_count": 1,
                            "chunk_count": 1,
                            "primary_sources": [
                                {"document_id": "doc_fixture", "title": "Primary source", "source_url": record_url}
                            ],
                            "key_claims": ["Source-document chunks available: 1."],
                            "evidence_excerpts": [
                                {
                                    "title": "Primary source",
                                    "source_url": record_url,
                                    "excerpt": "Source-document chunks available for record-specific source reread.",
                                }
                            ],
                            "content_digest": "Current artifact was produced by a shallow fallback.",
                        },
                        "mechanism_explanation": (
                            "What mechanism, architecture, or workflow explains this signal? "
                            "Record-specific source reread is required before rendering."
                        ),
                        "research_problem_reframe": {
                            "research_question": "What happened, and what is the original evidence?"
                        },
                        "novelty_gap_map": {
                            "gaps": ["Source-document chunks available but record-specific source reread is missing."],
                            "ignored_variables": ["WebUI/debug repair fields."],
                        },
                        "method_transfer_candidates": [
                            {
                                "target_domain": "WebUI/debug",
                                "how_to_try": "Record-specific source reread should repair this candidate.",
                            }
                        ],
                        "invention_hypotheses": [
                            {
                                "title": "Current artifact needs record-specific source reread.",
                                "claim": "Current artifact was produced by a shallow fallback.",
                            }
                        ],
                        "experiment_blueprints": [
                            {
                                "title": "Record-specific source reread repair task",
                                "evaluation_metric": "WebUI/debug completeness",
                                "minimal_experiment": "Use this seed as the original repair task.",
                            }
                        ],
                        "implementation_architecture": {
                            "build_path": ["Record-specific source reread repair task."]
                        },
                        "personal_research_fit": {
                            "why_it_matters_for_user": "Current artifact is a WebUI/debug placeholder.",
                            "study_path": ["record-specific source reread"],
                        },
                        "next_build_tasks": [
                            {"title": "Record-specific source reread repair task"}
                        ],
                        "next_exploration_tasks": [
                            {
                                "query": "record-specific source reread repair task",
                                "rationale": "Current artifact needs WebUI/debug repair.",
                            }
                        ],
                    }
                }
            },
        )
        conn.commit()

        result = build_report_family(
            conn,
            run_id="report_family_test",
            artifact_dir=artifact_dir,
            project_root=project_root,
            products_path=project_root / "config" / "output-products.yaml",
            product_ids=("ai_daily_brief_obsidian_private",),
        )
        task_row = conn.execute(
            "SELECT task_type, task_json FROM exploration_tasks WHERE topic_id = 'topic_research_workflow'"
        ).fetchone()

    text = (Path(result["report_dir"]) / "ai-daily-brief.obsidian-private.zh.md").read_text(encoding="utf-8")
    assert "Internal placeholder analysis should stay out of formal daily cards" in text
    assert "#### 技术 / 论文 / 机制讲解" not in text
    assert "Source-document chunks available" not in text
    assert "record-specific source reread" not in text.lower()
    assert result["quality_gate"]["summary"]["analysisReadySignalCount"] == 0
    assert task_row is not None
    assert task_row["task_type"] == "record_insight_repair"
    payload = json.loads(task_row["task_json"])
    assert "missing_record_key_claims" in payload["reason"]
    assert "missing_record_mechanism" in payload["reason"]
    assert "missing_record_experiment_blueprint" in payload["reason"]


def test_report_family_rejects_record_insight_without_invention_depth(tmp_path: Path) -> None:
    db = tmp_path / "run.sqlite"
    init_sqlite(db)
    project_root = tmp_path
    artifact_dir = project_root / "artifacts" / "runs" / "2026-06-04" / "shallow_invention_report_run"
    (project_root / "config").mkdir()
    artifact_dir.mkdir(parents=True)
    output_products_src = Path.cwd() / "config" / "output-products.yaml"
    (project_root / "config" / "output-products.yaml").write_text(output_products_src.read_text(encoding="utf-8"), encoding="utf-8")

    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _insert_source(conn, source_id="src_shallow", name="Shallow Source", source_type="research_page", platform="web")
        _insert_signal(
            conn,
            source_id="src_shallow",
            raw_id="raw_shallow",
            norm_id="norm_shallow",
            candidate_id="cand_shallow",
            title="Shallow invention fields should stay in Watchlist",
            summary="A card with mechanism and experiment but no transfer or personal build path is still too shallow.",
            url="https://example.com/shallow-invention",
            topics=["topic_research_workflow"],
            final_score=91.0,
            score_status="accepted",
            fact_status="candidate_signal",
        )
        _insert_analysis_artifact(
            conn,
            topic_id="topic_research_workflow",
            source_event_ids=["norm_shallow"],
            source_url="https://example.com/shallow-invention",
            status="pass",
        )
        row = conn.execute("SELECT id, artifact_json FROM analysis_artifacts WHERE topic_id='topic_research_workflow'").fetchone()
        artifact = json.loads(row["artifact_json"])
        insight = artifact["record_insights"]["norm_shallow"]
        insight.pop("method_transfer_candidates", None)
        insight.pop("personal_research_fit", None)
        insight.pop("implementation_architecture", None)
        insight.pop("next_build_tasks", None)
        insight.pop("next_exploration_tasks", None)
        conn.execute("UPDATE analysis_artifacts SET artifact_json=? WHERE id=?", (json.dumps(artifact, ensure_ascii=False), row["id"]))
        conn.commit()

        result = build_report_family(
            conn,
            run_id="report_family_test",
            artifact_dir=artifact_dir,
            project_root=project_root,
            products_path=project_root / "config" / "output-products.yaml",
            product_ids=("ai_daily_brief_obsidian_private",),
        )
        task_row = conn.execute(
            "SELECT task_type, task_json FROM exploration_tasks WHERE topic_id = 'topic_research_workflow'"
        ).fetchone()

    text = (Path(result["report_dir"]) / "ai-daily-brief.obsidian-private.zh.md").read_text(encoding="utf-8")
    assert "Shallow invention fields should stay in Watchlist" in text
    assert "#### 技术 / 论文 / 机制讲解" not in text
    source_index = text.split("## Source Index", 1)[1]
    assert "[Shallow invention fields should stay in Watchlist](https://example.com/shallow-invention)" in source_index
    assert task_row is not None
    payload = json.loads(task_row["task_json"])
    assert "missing_record_method_transfer" in payload["reason"]
    assert "missing_record_personal_or_build_path" in payload["reason"]
    assert "missing_record_next_exploration_task" in payload["reason"]


def test_report_family_gates_homepage_or_index_signals(tmp_path: Path) -> None:
    db = tmp_path / "run.sqlite"
    init_sqlite(db)
    project_root = tmp_path
    artifact_dir = project_root / "artifacts" / "runs" / "2026-06-04" / "report_family_test"
    (project_root / "config").mkdir()
    artifact_dir.mkdir(parents=True)
    output_products_src = Path.cwd() / "config" / "output-products.yaml"
    (project_root / "config" / "output-products.yaml").write_text(output_products_src.read_text(encoding="utf-8"), encoding="utf-8")

    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _insert_source(conn, source_id="src_anthropic_news", name="Anthropic News", source_type="official_blog", platform="web")
        _insert_signal(
            conn,
            source_id="src_anthropic_news",
            raw_id="raw_news_index",
            norm_id="norm_news_index",
            candidate_id="cand_news_index",
            title="News",
            summary="A news index page is not specific enough for a formal research card.",
            url="https://www.anthropic.com/news",
            topics=["topic_ai_for_science"],
            final_score=92.0,
            score_status="accepted",
            fact_status="candidate_signal",
        )
        _insert_analysis_artifact(
            conn,
            topic_id="topic_ai_for_science",
            source_event_ids=["norm_news_index"],
            source_url="https://www.anthropic.com/news",
            status="pass",
        )
        conn.commit()

        result = build_report_family(
            conn,
            run_id="report_family_test",
            artifact_dir=artifact_dir,
            project_root=project_root,
            products_path=project_root / "config" / "output-products.yaml",
            product_ids=("ai_daily_brief_obsidian_private",),
        )
        task_row = conn.execute(
            """
            SELECT task_type, status, priority, query, task_json
            FROM exploration_tasks
            WHERE topic_id = 'topic_ai_for_science'
            """
        ).fetchone()
        gate = json.loads((artifact_dir / "report-promotion-gate.json").read_text(encoding="utf-8"))

    note = Path(result["report_dir"]) / "ai-daily-brief.obsidian-private.zh.md"
    text = note.read_text(encoding="utf-8")
    assert "News" in text
    assert "#### 技术 / 论文 / 机制讲解" not in text
    assert task_row is not None
    assert task_row["task_type"] == "source_specific_article_discovery"
    assert task_row["status"] == "queued"
    payload = json.loads(task_row["task_json"])
    assert payload["reason"] == "index_or_homepage_signal"
    assert gate["status"] == "repair_proposed"


def test_report_family_generates_source_document_backfill_for_missing_chunks(tmp_path: Path) -> None:
    db = tmp_path / "run.sqlite"
    init_sqlite(db)
    project_root = tmp_path
    artifact_dir = project_root / "artifacts" / "runs" / "2026-06-04" / "report_family_test"
    (project_root / "config").mkdir()
    artifact_dir.mkdir(parents=True)
    output_products_src = Path.cwd() / "config" / "output-products.yaml"
    (project_root / "config" / "output-products.yaml").write_text(output_products_src.read_text(encoding="utf-8"), encoding="utf-8")

    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _insert_source(conn, source_id="src_worldlabs", name="World Labs", source_type="research_page", platform="web")
        _insert_signal(
            conn,
            source_id="src_worldlabs",
            raw_id="raw_world",
            norm_id="norm_world",
            candidate_id="cand_world",
            title="World model taxonomy article",
            summary="A high-value article that needs original chunks before formal analysis.",
            url="https://example.com/world-model-taxonomy",
            topics=["topic_ai_for_science"],
            final_score=91.0,
            score_status="accepted",
            fact_status="candidate_signal",
        )
        _insert_analysis_artifact(
            conn,
            topic_id="topic_ai_for_science",
            source_event_ids=["norm_world"],
            source_url="https://example.com/world-model-taxonomy",
            status="backlog",
        )
        conn.execute(
            """
            UPDATE analysis_artifacts
            SET artifact_json = json_set(artifact_json, '$.source_document_context.chunk_count', 0,
                                                        '$.source_document_context.chunks', json_array()),
                quality_json = json_set(quality_json, '$.status', 'backlog',
                                                       '$.weighted_score', 0.51,
                                                       '$.blockers', json_array('missing_source_document_chunks'))
            WHERE topic_id = 'topic_ai_for_science'
            """
        )
        conn.commit()

        build_report_family(
            conn,
            run_id="report_family_test",
            artifact_dir=artifact_dir,
            project_root=project_root,
            products_path=project_root / "config" / "output-products.yaml",
            product_ids=("ai_daily_brief_obsidian_private",),
        )
        task_row = conn.execute(
            """
            SELECT task_type, status, priority, privacy_scope, query, task_json
            FROM exploration_tasks
            WHERE topic_id = 'topic_ai_for_science'
            """
        ).fetchone()
        gate = json.loads((artifact_dir / "report-promotion-gate.json").read_text(encoding="utf-8"))

    assert task_row is not None
    assert task_row["task_type"] == "source_document_backfill"
    assert task_row["status"] == "queued"
    assert task_row["priority"] == "p0"
    assert task_row["privacy_scope"] == "public"
    assert "original source fulltext chunks" in task_row["query"]
    payload = json.loads(task_row["task_json"])
    assert payload["reason"] == "missing_source_document_chunks"
    assert payload["generated_by"] == "report-promotion-gate-v1"
    assert payload["event_route"] == "research"
    assert "original article/paper/blog/source chunks for this exact record" in payload["required_evidence"]
    assert "related paper lineage, author/lab/project context, or code/reproduction entry point when applicable" in payload["required_evidence"]
    assert "research_problem_reframe converts the source into a falsifiable research question" in payload["success_criteria"]
    assert payload["provider_hints"][:2] == ["brave_web", "hn_algolia"]
    assert payload["source_record_id"] == "norm_world"
    assert "document_grounding.ensure" in payload["output_routes"]
    assert "daily_heavy.analyze" in payload["output_routes"]
    assert payload["analysis_state"]["blockers"] == ["missing_source_document_chunks"]
    schedule = schedule_exploration_backlog(
        sqlite3.connect(db),
        run_id="report_gate_repair_schedule_test",
        artifact_dir=artifact_dir,
        budget_points=4,
        limit=10,
        execute_private=False,
        generated_by="report-promotion-gate-v1",
    )
    assert schedule["queued_count"] == 1
    assert schedule["queued"][0]["task_type"] == "source_document_backfill"
    assert gate["status"] == "repair_proposed"
    assert gate["summary"]["gatedWatchlistRepairTaskCount"] == 1
    assert gate["repairExecutionPlan"]["status"] == "repair_needed"
    assert gate["repairExecutionPlan"]["taskTypeCounts"]["source_document_backfill"] == 1


def test_report_family_renders_repairable_backlog_without_claiming_quality_pass(tmp_path: Path) -> None:
    db = tmp_path / "run.sqlite"
    init_sqlite(db)
    project_root = tmp_path
    artifact_dir = project_root / "artifacts" / "runs" / "2026-06-04" / "report_family_test"
    (project_root / "config").mkdir()
    artifact_dir.mkdir(parents=True)
    output_products_src = Path.cwd() / "config" / "output-products.yaml"
    (project_root / "config" / "output-products.yaml").write_text(output_products_src.read_text(encoding="utf-8"), encoding="utf-8")

    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _insert_source(conn, source_id="src_openai_research", name="OpenAI Research", source_type="research_page", platform="web")
        for idx in range(3):
            _insert_signal(
                conn,
                source_id="src_openai_research",
                raw_id=f"raw_repair_{idx}",
                norm_id=f"norm_repair_{idx}",
                candidate_id=f"cand_repair_{idx}",
                title=f"Repairable deep signal {idx}",
                summary="This signal has a grounded topic analysis artifact but still needs expert-lens repair.",
                url=f"https://openai.com/research/repairable-{idx}",
                topics=["topic_research_workflow"],
                final_score=72.0,
                score_status="shortlisted",
                fact_status="candidate_signal",
            )
        _insert_analysis_artifact(
            conn,
            topic_id="topic_research_workflow",
            source_event_ids=["norm_repair_0", "norm_repair_1", "norm_repair_2"],
            source_url="https://openai.com/research/repairable-0",
            status="backlog",
            chunk_sources=[
                (f"Repairable deep signal {idx}", f"https://openai.com/research/repairable-{idx}")
                for idx in range(3)
            ],
        )
        conn.execute(
            """
            UPDATE analysis_artifacts
            SET quality_json = json_set(quality_json, '$.status', 'backlog',
                                                   '$.weighted_score', 0.82,
                                                   '$.blockers', json_array('expert_lens_depth_below_9_5'))
            WHERE topic_id = 'topic_research_workflow'
            """
        )
        conn.commit()

        result = build_report_family(
            conn,
            run_id="report_family_test",
            artifact_dir=artifact_dir,
            project_root=project_root,
            products_path=project_root / "config" / "output-products.yaml",
            product_ids=("ai_daily_brief_obsidian_private",),
        )

        note = Path(result["report_dir"]) / "ai-daily-brief.obsidian-private.zh.md"
        text = note.read_text(encoding="utf-8")
        assert "Repairable deep signal" in text
        assert "#### 技术 / 论文 / 机制讲解" in text
        gate = json.loads((artifact_dir / "report-promotion-gate.json").read_text(encoding="utf-8"))
        assert gate["status"] == "repair_proposed"
        assert gate["summary"]["repairTaskCount"] >= 1
        assert gate["summary"]["promotedSignalEventCount"] >= 3
        task_count = conn.execute(
            "SELECT COUNT(*) FROM exploration_tasks WHERE task_type = 'expert_lens_depth_repair' AND status = 'queued'"
        ).fetchone()[0]
        assert task_count >= 1
        promoted_count = conn.execute(
            "SELECT COUNT(*) FROM signal_events WHERE json_extract(signal_json, '$.promoted_by') = 'report-promotion-gate-v1'"
        ).fetchone()[0]
    assert promoted_count >= 3


def test_report_family_reads_analysis_ready_promoted_signals_across_runs(tmp_path: Path) -> None:
    db = tmp_path / "run.sqlite"
    init_sqlite(db)
    project_root = tmp_path
    artifact_dir = project_root / "artifacts" / "runs" / "2026-06-04" / "promoted_report_run"
    (project_root / "config").mkdir()
    artifact_dir.mkdir(parents=True)
    output_products_src = Path.cwd() / "config" / "output-products.yaml"
    (project_root / "config" / "output-products.yaml").write_text(output_products_src.read_text(encoding="utf-8"), encoding="utf-8")

    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _insert_source(conn, source_id="src_research_blog", name="Research Blog", source_type="personal_blog", platform="blog")
        _insert_signal(
            conn,
            source_id="src_research_blog",
            raw_id="raw_promoted",
            norm_id="norm_promoted",
            candidate_id="cand_promoted",
            title="Promoted signal from an earlier score run",
            summary="This signal was scored in an earlier run and later promoted after analysis-first grounding.",
            url="https://example.com/promoted-signal",
            topics=["topic_research_workflow"],
            final_score=72.0,
            score_status="shortlisted",
            fact_status="candidate_signal",
        )
        _insert_analysis_artifact(
            conn,
            topic_id="topic_research_workflow",
            source_event_ids=["norm_promoted"],
            source_url="https://example.com/promoted-signal",
            status="backlog",
        )
        conn.execute("UPDATE signal_scores SET run_id = 'earlier_score_run' WHERE candidate_id = 'cand_promoted'")
        conn.execute(
            """
            UPDATE signal_events
            SET signal_json = ?
            WHERE normalized_event_id = 'norm_promoted'
            """,
            (
                json.dumps(
                    {
                        "promoted_by": "analysis-ready-signal-promotion-v1",
                        "promotion_reason": "analysis_ready_cross_run_bridge",
                        "analysis_topic_id": "topic_research_workflow",
                        "analysis_artifact_id": "analysis_artifact_topic_research_workflow",
                        "score_run_id": "earlier_score_run",
                        "score_status": "shortlisted",
                        "fact_status": "candidate_signal",
                    },
                    ensure_ascii=False,
                    sort_keys=True,
                ),
            ),
        )
        conn.commit()

        result = build_report_family(
            conn,
            run_id="new_report_run_without_scores",
            artifact_dir=artifact_dir,
            project_root=project_root,
            products_path=project_root / "config" / "output-products.yaml",
            product_ids=("ai_daily_brief_obsidian_private",),
        )
        gate = json.loads((artifact_dir / "report-promotion-gate.json").read_text(encoding="utf-8"))

    note = Path(result["report_dir"]) / "ai-daily-brief.obsidian-private.zh.md"
    text = note.read_text(encoding="utf-8")
    assert gate["summary"]["analysisReadySignalCount"] == 1
    assert gate["summary"]["promotedSignalEventCount"] == 1
    assert "Promoted signal from an earlier score run" in text
    assert "analysis-first gate" not in text


def test_report_family_strict_analysis_scope_excludes_historical_promotions_and_artifacts(
    tmp_path: Path,
) -> None:
    db = tmp_path / "run.sqlite"
    init_sqlite(db)
    project_root = tmp_path
    artifact_dir = project_root / "artifacts" / "runs" / "2026-06-04" / "strict_report_run"
    (project_root / "config").mkdir()
    artifact_dir.mkdir(parents=True)
    output_products_src = Path.cwd() / "config" / "output-products.yaml"
    (project_root / "config" / "output-products.yaml").write_text(
        output_products_src.read_text(encoding="utf-8"),
        encoding="utf-8",
    )

    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _insert_source(
            conn,
            source_id="src_research_blog",
            name="Research Blog",
            source_type="personal_blog",
            platform="blog",
        )
        _insert_signal(
            conn,
            source_id="src_research_blog",
            raw_id="raw_historical_promoted",
            norm_id="norm_historical_promoted",
            candidate_id="cand_historical_promoted",
            title="Historical promotion must not enter today's strict report",
            summary="A prior run's research card.",
            url="https://example.com/historical-promoted",
            topics=["topic_research_workflow"],
            final_score=72.0,
            score_status="shortlisted",
            fact_status="candidate_signal",
        )
        _insert_analysis_artifact(
            conn,
            topic_id="topic_research_workflow",
            source_event_ids=["norm_historical_promoted"],
            source_url="https://example.com/historical-promoted",
            status="backlog",
        )
        conn.execute(
            """
            UPDATE analysis_artifacts
            SET analysis_run_id='analysis_historical', run_id='historical_contract_run'
            WHERE topic_id='topic_research_workflow'
            """
        )
        conn.execute(
            """
            UPDATE signal_events
            SET signal_json=?
            WHERE normalized_event_id='norm_historical_promoted'
            """,
            (
                json.dumps(
                    {
                        "promoted_by": "analysis-ready-signal-promotion-v1",
                        "analysis_run_id": "analysis_historical",
                        "analysis_contract_run_id": "historical_contract_run",
                        "analysis_topic_id": "topic_research_workflow",
                        "fact_status": "candidate_signal",
                    },
                    sort_keys=True,
                ),
            ),
        )
        conn.commit()

        promoted = _load_promoted_signal_records(
            conn,
            analysis_run_id="analysis_current_post",
        )
        analyses = _load_analysis_artifacts(
            conn,
            run_id="current_contract_run",
            analysis_run_id="analysis_current_post",
        )
        result = build_report_family(
            conn,
            run_id="current_contract_run",
            artifact_dir=artifact_dir,
            project_root=project_root,
            products_path=project_root / "config" / "output-products.yaml",
            product_ids=("ai_daily_brief_obsidian_private",),
            analysis_run_id="analysis_current_post",
        )

    note = Path(result["report_dir"]) / "ai-daily-brief.obsidian-private.zh.md"
    assert promoted == []
    assert analyses == {}
    assert "Historical promotion must not enter today's strict report" not in note.read_text(
        encoding="utf-8"
    )


def test_report_family_renders_finance_items_with_market_sections(tmp_path: Path) -> None:
    db = tmp_path / "run.sqlite"
    init_sqlite(db)
    project_root = tmp_path
    artifact_dir = project_root / "artifacts" / "runs" / "2026-06-04" / "finance_report_run"
    (project_root / "config").mkdir()
    artifact_dir.mkdir(parents=True)
    output_products_src = Path.cwd() / "config" / "output-products.yaml"
    (project_root / "config" / "output-products.yaml").write_text(output_products_src.read_text(encoding="utf-8"), encoding="utf-8")

    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _insert_source(
            conn,
            source_id="src_market_fixture",
            name="Market Fixture",
            source_type="market_data",
            platform="yahoo_finance",
        )
        _insert_signal(
            conn,
            source_id="src_market_fixture",
            raw_id="raw_market_fixture",
            norm_id="norm_market_fixture",
            candidate_id="cand_market_fixture",
            title="NVIDIA",
            summary="NVIDIA: 210.69 USD (+2.95%). AI infrastructure bellwether market move.",
            url="https://finance.yahoo.com/quote/NVDA",
            topics=["topic_ai_capital", "topic_ai_infra"],
            final_score=76.0,
            score_status="accepted",
            fact_status="market_snapshot_requires_cross_check",
        )
        _insert_analysis_artifact(
            conn,
            topic_id="topic_ai_capital",
            source_event_ids=["norm_market_fixture"],
            source_url="https://finance.yahoo.com/quote/NVDA",
            chunk_sources=[
                (
                    "NVIDIA",
                    "https://finance.yahoo.com/quote/NVDA",
                )
            ],
        )
        row = conn.execute(
            "SELECT artifact_json FROM analysis_artifacts WHERE topic_id = ?",
            ("topic_ai_capital",),
        ).fetchone()
        artifact = json.loads(row["artifact_json"])
        artifact["source_document_context"]["chunks"][0]["excerpt"] = (
            "# Synthesis: NVIDIA earnings capex guidance AI infrastructure supply chain rates Section 174 shareholder pressure "
            "Source: getinfo://exploration-synthesis/task_finance_seed Provider: deep_research_synthesis "
            "Deep research synthesis for 'NVIDIA earnings capex guidance AI infrastructure supply chain rates Section 174 shareholder pressure'."
        )
        finance_links = {
            "summary": "NVIDIA 的价格信号需要连接到 AI capex、GPU supply、hyperscaler demand 和利率背景，而不是只看单日涨跌。",
            "market_snapshots": [
                {
                    "title": "NVIDIA",
                    "symbol": "NVDA",
                    "change_percent": 2.95,
                    "source_url": "https://finance.yahoo.com/quote/NVDA",
                    "ai_infra_role": "GPU and AI infrastructure bellwether",
                }
            ],
            "catalyst_chain": [
                {
                    "question": "Is the move supported by earnings guidance, AI capex demand, or supply-chain evidence?",
                    "evidence_status": "needs_cross_check",
                },
                {
                    "question": "Do rates, dollar liquidity, or valuation pressure explain the move better than company fundamentals?",
                    "evidence_status": "needs_cross_check",
                },
            ],
            "verification_tasks": [
                "Read NVIDIA investor relations updates, latest earnings call, and capex/order commentary.",
                "Compare NVDA with AMD, TSMC, ASML, hyperscalers, rates, and semiconductor index movement.",
            ],
            "policy_terms": ["rates", "AI capex", "supply chain"],
            "risks": ["A single quote page cannot prove AI demand or capex causality without independent filings or management commentary."],
        }
        artifact["finance_policy_links"] = finance_links
        artifact["record_insights"]["norm_market_fixture"]["finance_policy_links"] = finance_links
        conn.execute(
            "UPDATE analysis_artifacts SET artifact_json = ? WHERE topic_id = ?",
            (json.dumps(artifact, ensure_ascii=False, sort_keys=True), "topic_ai_capital"),
        )
        conn.commit()

        result = build_report_family(
            conn,
            run_id="report_family_test",
            artifact_dir=artifact_dir,
            project_root=project_root,
            products_path=project_root / "config" / "output-products.yaml",
            product_ids=("ai_daily_brief_obsidian_private",),
        )

    text = (Path(result["report_dir"]) / "ai-daily-brief.obsidian-private.zh.md").read_text(encoding="utf-8")
    finance_block = text[text.index("### Finance Info") :]
    assert "### 1. NVIDIA" in finance_block
    assert "#### 市场变动" in finance_block
    assert "#### 可能的 catalyst chain" in finance_block
    assert "#### 研究 / 实验落点" in finance_block
    assert "可转化的科研问题" in finance_block
    assert "price-only note" in finance_block
    assert "catalyst-chain" in finance_block
    assert "方法迁移" in finance_block
    assert "artifact recovery smoke test" not in finance_block
    assert "paper reproduction" not in finance_block
    assert "公司基本面是否支持这次波动" in finance_block
    assert "宏观/估值压力是否比公司基本面更能解释这次波动" in finance_block
    assert "[NVIDIA](https://finance.yahoo.com/quote/NVDA)" in finance_block
    assert "Provider:" not in finance_block
    assert "getinfo://exploration-synthesis" not in finance_block
    assert "Deep research synthesis for" not in finance_block
    assert "#### 技术 / 论文 / 机制讲解" not in finance_block.split("## Topic Timelines", 1)[0]


def test_report_family_gates_finance_snapshot_without_catalyst_chain(tmp_path: Path) -> None:
    db = tmp_path / "run.sqlite"
    init_sqlite(db)
    project_root = tmp_path
    artifact_dir = project_root / "artifacts" / "runs" / "2026-06-04" / "finance_gate_run"
    (project_root / "config").mkdir()
    artifact_dir.mkdir(parents=True)
    output_products_src = Path.cwd() / "config" / "output-products.yaml"
    (project_root / "config" / "output-products.yaml").write_text(output_products_src.read_text(encoding="utf-8"), encoding="utf-8")

    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _insert_source(
            conn,
            source_id="src_market_fixture",
            name="Market Fixture",
            source_type="market_data",
            platform="yahoo_finance",
        )
        _insert_signal(
            conn,
            source_id="src_market_fixture",
            raw_id="raw_market_fixture",
            norm_id="norm_market_fixture",
            candidate_id="cand_market_fixture",
            title="NVIDIA",
            summary="NVIDIA: 210.69 USD (+2.95%). AI infrastructure bellwether market move.",
            url="https://finance.yahoo.com/quote/NVDA",
            topics=["topic_ai_capital", "topic_ai_infra"],
            final_score=76.0,
            score_status="accepted",
            fact_status="market_snapshot_requires_cross_check",
        )
        _insert_analysis_artifact(
            conn,
            topic_id="topic_ai_capital",
            source_event_ids=["norm_market_fixture"],
            source_url="https://finance.yahoo.com/quote/NVDA",
            chunk_sources=[("NVIDIA", "https://finance.yahoo.com/quote/NVDA")],
        )
        conn.commit()

        result = build_report_family(
            conn,
            run_id="report_family_test",
            artifact_dir=artifact_dir,
            project_root=project_root,
            products_path=project_root / "config" / "output-products.yaml",
            product_ids=("ai_daily_brief_obsidian_private",),
        )

        task = conn.execute(
            "SELECT task_type, task_json FROM exploration_tasks WHERE task_type = 'finance_policy_backfill'"
        ).fetchone()
        assert task is not None
        payload = json.loads(task["task_json"])
        assert "finance_policy_links.catalyst_chain" in " ".join(payload["success_criteria"])
        assert "earnings/capex/guidance evidence" in payload["required_evidence"]

    text = (Path(result["report_dir"]) / "ai-daily-brief.obsidian-private.zh.md").read_text(encoding="utf-8")
    assert "### 1. NVIDIA" not in text
    assert "缺金融/政策因果链" in text
    assert "先补 catalyst chain" in text


def test_report_family_gates_finance_snapshot_with_shallow_catalyst_labels(tmp_path: Path) -> None:
    db = tmp_path / "run.sqlite"
    init_sqlite(db)
    project_root = tmp_path
    artifact_dir = project_root / "artifacts" / "runs" / "2026-06-04" / "finance_shallow_gate_run"
    (project_root / "config").mkdir()
    artifact_dir.mkdir(parents=True)
    output_products_src = Path.cwd() / "config" / "output-products.yaml"
    (project_root / "config" / "output-products.yaml").write_text(output_products_src.read_text(encoding="utf-8"), encoding="utf-8")

    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _insert_source(
            conn,
            source_id="src_market_fixture",
            name="Market Fixture",
            source_type="market_data",
            platform="yahoo_finance",
        )
        _insert_signal(
            conn,
            source_id="src_market_fixture",
            raw_id="raw_market_fixture",
            norm_id="norm_market_fixture",
            candidate_id="cand_market_fixture",
            title="NVIDIA",
            summary="NVIDIA: 210.69 USD (+2.95%). AI infrastructure bellwether market move.",
            url="https://finance.yahoo.com/quote/NVDA",
            topics=["topic_ai_capital", "topic_ai_infra"],
            final_score=82.0,
            score_status="accepted",
            fact_status="market_snapshot_requires_cross_check",
        )
        _insert_analysis_artifact(
            conn,
            topic_id="topic_ai_capital",
            source_event_ids=["norm_market_fixture"],
            source_url="https://finance.yahoo.com/quote/NVDA",
            chunk_sources=[("NVIDIA", "https://finance.yahoo.com/quote/NVDA")],
        )
        row = conn.execute(
            "SELECT artifact_json FROM analysis_artifacts WHERE topic_id = ?",
            ("topic_ai_capital",),
        ).fetchone()
        artifact = json.loads(row["artifact_json"])
        shallow_finance = {
            "summary": "NVIDIA moved today and should be watched as an AI market signal.",
            "market_snapshots": [
                {
                    "title": "NVIDIA",
                    "symbol": "NVDA",
                    "change_percent": 2.95,
                    "source_url": "https://finance.yahoo.com/quote/NVDA",
                    "ai_infra_role": "AI-linked market indicator",
                }
            ],
            "catalyst_chain": [
                {
                    "question": "Is this market move important enough to watch?",
                    "evidence_status": "needs_cross_check",
                }
            ],
            "verification_tasks": [
                "Check another market page and decide whether the same stock is still moving tomorrow."
            ],
            "policy_terms": [],
            "risks": ["This is still only a price snapshot."],
        }
        artifact["finance_policy_links"] = shallow_finance
        artifact["record_insights"]["norm_market_fixture"]["finance_policy_links"] = shallow_finance
        conn.execute(
            "UPDATE analysis_artifacts SET artifact_json = ? WHERE topic_id = ?",
            (json.dumps(artifact, ensure_ascii=False, sort_keys=True), "topic_ai_capital"),
        )
        conn.commit()

        result = build_report_family(
            conn,
            run_id="report_family_test",
            artifact_dir=artifact_dir,
            project_root=project_root,
            products_path=project_root / "config" / "output-products.yaml",
            product_ids=("ai_daily_brief_obsidian_private",),
        )
        task = conn.execute(
            "SELECT task_json FROM exploration_tasks WHERE task_type = 'finance_policy_backfill'"
        ).fetchone()
        assert task is not None
        payload = json.loads(task["task_json"])
        assert "supply-chain or AI infrastructure evidence" in payload["required_evidence"]
        assert "rates/liquidity/tax/accounting context" in payload["required_evidence"]

    text = (Path(result["report_dir"]) / "ai-daily-brief.obsidian-private.zh.md").read_text(encoding="utf-8")
    assert "### 1. NVIDIA" not in text
    assert "缺金融/政策因果链" in text


def test_report_family_prefers_record_insight_over_topic_template(tmp_path: Path) -> None:
    db = tmp_path / "run.sqlite"
    init_sqlite(db)
    project_root = tmp_path
    artifact_dir = project_root / "artifacts" / "runs" / "2026-06-04" / "record_insight_report_run"
    (project_root / "config").mkdir()
    artifact_dir.mkdir(parents=True)
    output_products_src = Path.cwd() / "config" / "output-products.yaml"
    (project_root / "config" / "output-products.yaml").write_text(output_products_src.read_text(encoding="utf-8"), encoding="utf-8")

    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _insert_source(conn, source_id="src_paper_fixture", name="Paper Fixture", source_type="paper_index", platform="arxiv")
        _insert_signal(
            conn,
            source_id="src_paper_fixture",
            raw_id="raw_transparency",
            norm_id="norm_transparency",
            candidate_id="cand_transparency",
            title="How Transparent is DiffusionGemma?",
            summary="Reasoning transparency and interpretability for latent diffusion-style computation.",
            url="https://arxiv.org/abs/2606.20560",
            topics=["topic_formal_reasoning"],
            final_score=82.0,
            score_status="accepted",
            fact_status="candidate_signal",
        )
        _insert_analysis_artifact(
            conn,
            topic_id="topic_formal_reasoning",
            source_event_ids=["norm_transparency"],
            source_url="https://arxiv.org/abs/2606.20560",
            extra_artifact={
                "record_insights": {
                    "norm_transparency": {
                        "domain_profile": {
                            "domain": "safety and interpretability runtime",
                            "learning_prerequisites": [
                                "model interpretability",
                                "latent representation probing",
                                "debugging traces",
                                "safety evaluation",
                            ],
                        },
                        "source_document_reading": {
                            "chunk_count": 1,
                            "document_count": 1,
                            "primary_sources": [
                                {"document_id": "doc_transparency", "title": "How Transparent is DiffusionGemma?", "source_url": "https://arxiv.org/abs/2606.20560"}
                            ],
                            "key_claims": ["DiffusionGemma raises a latent-state transparency question."],
                            "evidence_excerpts": [
                                {
                                    "title": "How Transparent is DiffusionGemma?",
                                    "source_url": "https://arxiv.org/abs/2606.20560",
                                    "excerpt": "DiffusionGemma raises a latent-state transparency question for interpretability and debugging.",
                                }
                            ],
                        },
                        "mechanism_explanation": "Latent-state interpretability should compare variable transparency, algorithm transparency, and debugging usefulness.",
                        "research_problem_reframe": {
                            "research_question": "Can latent reasoning expose intermediate states well enough for debugging and alignment?"
                        },
                        "novelty_gap_map": {
                            "gaps": ["Latent-state transparency claims often lack a debugging-task benchmark that measures whether observers can actually fix failures."],
                            "ignored_variables": ["probe faithfulness", "human debugging time", "failure localization precision"],
                        },
                            "experiment_blueprints": [
                                {
                                    "title": "Latent-state observability smoke test",
                                    "tier": "smoke_test",
                                    "evaluation_metric": "state interpretability",
                                    "minimal_experiment": "Compare variable transparency, algorithm transparency, and debugging usefulness on a tiny latent-state task suite.",
                                    "falsification_criteria": "Latent-state displays do not improve debugging success over token-level traces.",
                                }
                            ],
                        "method_transfer_candidates": [
                            {
                                "target_domain": "interpretability dashboards",
                                "how_to_try": "Build a small probe dashboard for latent states and validate whether users can localize model failures faster than with text-only traces.",
                            }
                        ],
                        "invention_hypotheses": [
                            {
                                "title": "DiffusionGemma: observability may be the real bottleneck",
                                "claim": "The research opportunity is to measure latent trajectory observability.",
                            }
                        ],
                        "personal_research_fit": {
                            "why_it_matters_for_user": "This can become a StudyOS experiment for evaluating whether hidden model states are useful as a learning and debugging interface.",
                            "study_path": ["latent representation probing", "debugging eval design", "interpretability dashboards"],
                        },
                        "next_exploration_tasks": [
                            {
                                "query": "DiffusionGemma latent state transparency debugging benchmark code probe dashboard",
                                "rationale": "Find code, eval tasks, and negative results before treating transparency as useful observability.",
                            }
                        ],
                    }
                }
            },
        )
        conn.commit()

        result = build_report_family(
            conn,
            run_id="report_family_test",
            artifact_dir=artifact_dir,
            project_root=project_root,
            products_path=project_root / "config" / "output-products.yaml",
            product_ids=("ai_daily_brief_obsidian_private", "research_brief"),
        )

    text = (Path(result["report_dir"]) / "ai-daily-brief.obsidian-private.zh.md").read_text(encoding="utf-8")
    research_text = (Path(result["report_dir"]) / "research-brief.zh.md").read_text(encoding="utf-8")
    assert "Latent-state interpretability should compare variable transparency" in text
    assert "Can latent reasoning expose intermediate states" in text
    assert "Latent-state observability smoke test" in text
    assert "可验证假设" in text
    assert "DiffusionGemma" in text
    assert "interpretability dashboards" in text
    assert "model interpretability" in text
    assert "**Topics:** Safety Runtime" in text
    assert "proof assistant basics" not in text
    assert "Earlier benchmark" not in text
    assert "How should agent workflow artifacts become a reproducibility layer" not in text
    assert "安全与可解释 runtime：1 条相关信号" in research_text
    assert "形式化推理：1 条相关信号" not in research_text
    assert "How Transparent is DiffusionGemma?" in research_text
    assert "可转化的科研问题" in research_text
    assert "可验证假设" in research_text
    assert "实验路径" in research_text
    assert "How Transparent is DiffusionGemma?：Can latent reasoning expose intermediate states" not in research_text


def test_english_daily_prefers_record_insight_over_topic_template(tmp_path: Path) -> None:
    db = tmp_path / "run.sqlite"
    init_sqlite(db)
    project_root = tmp_path
    artifact_dir = project_root / "artifacts" / "runs" / "2026-06-04" / "english_record_insight_report_run"
    (project_root / "config").mkdir()
    artifact_dir.mkdir(parents=True)
    output_products_src = Path.cwd() / "config" / "output-products.yaml"
    (project_root / "config" / "output-products.yaml").write_text(output_products_src.read_text(encoding="utf-8"), encoding="utf-8")

    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _insert_source(conn, source_id="src_paper_fixture", name="Paper Fixture", source_type="paper_index", platform="arxiv")
        _insert_signal(
            conn,
            source_id="src_paper_fixture",
            raw_id="raw_transparency_en",
            norm_id="norm_transparency_en",
            candidate_id="cand_transparency_en",
            title="How Transparent is DiffusionGemma?",
            summary="Reasoning transparency and interpretability for latent diffusion-style computation.",
            url="https://arxiv.org/abs/2606.20560",
            topics=["topic_formal_reasoning"],
            final_score=82.0,
            score_status="accepted",
            fact_status="candidate_signal",
        )
        _insert_analysis_artifact(
            conn,
            topic_id="topic_formal_reasoning",
            source_event_ids=["norm_transparency_en"],
            source_url="https://arxiv.org/abs/2606.20560",
            chunk_sources=[
                ("How Transparent is DiffusionGemma?", "https://arxiv.org/abs/2606.20560"),
                ("Unrelated topic-level chunk", "https://example.com/unrelated-topic-chunk"),
            ],
            extra_artifact={
                "source_links": [
                    {
                        "title": "DiffusionGemma paper",
                        "url": "https://arxiv.org/abs/2606.20560",
                        "layer": "fact",
                        "privacy_level": "public",
                    },
                    {
                        "title": "Latent observability benchmark repo",
                        "url": "https://github.com/example/latent-observability-benchmark",
                        "layer": "fact",
                        "privacy_level": "public",
                    },
                ],
                "paper_lineage": {
                    "lineage_summary": "DiffusionGemma should be traced through latent-state observability, interpretability probes, and debugging benchmarks.",
                    "source_document_chunks": [
                        {
                            "document_id": "doc_transparency_en",
                            "chunk_id": "chunk_transparency_en_0",
                            "source_url": "https://arxiv.org/abs/2606.20560",
                            "excerpt": "The paper frames latent-state transparency as useful only if it improves debugging and failure localization.",
                        }
                    ],
                },
                "reproduction_plan": {
                    "dataset": "latent-state debugging task suite",
                    "baseline": "token-level trace baseline",
                    "code_availability": "build a probe dashboard fixture",
                    "compute_estimate": "laptop-scale",
                    "minimal_experiment": "compare latent-state observability against a token-level baseline on debugging tasks",
                    "evaluation_metric": "debugging success rate and failure localization precision",
                },
                "record_insights": {
                    "norm_transparency_en": {
                        "domain_profile": {
                            "domain": "safety and interpretability runtime",
                            "learning_prerequisites": ["model interpretability"],
                        },
                        "source_document_reading": {
                            "chunk_count": 1,
                            "document_count": 1,
                            "primary_sources": [
                                {"document_id": "doc_transparency_en", "title": "How Transparent is DiffusionGemma?", "source_url": "https://arxiv.org/abs/2606.20560"}
                            ],
                            "content_digest": "DiffusionGemma record-local reading focuses on latent-state transparency.",
                            "key_claims": ["DiffusionGemma raises a latent-state transparency question."],
                            "evidence_excerpts": [
                                {
                                    "title": "How Transparent is DiffusionGemma?",
                                    "source_url": "https://arxiv.org/abs/2606.20560",
                                    "excerpt": "DiffusionGemma record-local reading focuses on latent-state transparency and debugging usefulness.",
                                }
                            ],
                        },
                        "mechanism_explanation": "Record-local mechanism: compare variable transparency, algorithm transparency, and debugging usefulness.",
                        "research_problem_reframe": {
                            "research_question": "Can latent reasoning expose intermediate states well enough for debugging and alignment?"
                        },
                        "novelty_gap_map": {
                            "gaps": ["Need a record-specific latent observability benchmark that tests debugging usefulness, not just readable traces."],
                            "ignored_variables": ["human repair time", "probe faithfulness", "failure localization precision"],
                        },
                        "method_transfer_candidates": [
                            {
                                "target_domain": "interpretability dashboards",
                                "how_to_try": "Transfer latent observability into a dashboard and test whether it improves failure localization on small debugging tasks.",
                            }
                        ],
                        "invention_hypotheses": [
                            {
                                "title": "DiffusionGemma: observability may be the real bottleneck",
                                "claim": "Latent-state traces should be judged by debugging success, not by subjective readability.",
                            },
                            {
                                "title": "DiffusionGemma: debugging usefulness may matter more than readable traces",
                                "claim": "A less readable trace can still be useful if it localizes failures more reliably.",
                            },
                        ],
                        "experiment_blueprints": [
                            {
                                "title": "Latent-state observability smoke test",
                                "tier": "smoke_test",
                                "evaluation_metric": "state interpretability",
                                "minimal_experiment": "Compare latent-state observability against a token-level baseline on a small debugging task suite.",
                                "falsification_criteria": "Latent observability does not improve failure localization over token-level traces.",
                            }
                        ],
                        "personal_research_fit": {
                            "why_it_matters_for_user": "This is a concrete candidate for a private research OS benchmark around interpretability as a debugging interface.",
                            "study_path": ["latent representations", "debugging benchmarks", "dashboard-driven evals"],
                        },
                        "next_exploration_tasks": [
                            {
                                "query": "DiffusionGemma interpretability transparency evaluation code authors related papers failure cases",
                                "rationale": "Backfill code, related papers, author comments, and failure cases before writing a stable research card.",
                            }
                        ],
                    }
                },
                "mechanism_explanation": "TOPIC TEMPLATE: proof-search systems and theorem proving should not leak into this English export.",
                "research_problem_reframe": {
                    "research_question": "How can proof-search systems generalize from learned mathematical tools?"
                },
                "invention_hypotheses": [
                    {"title": "TOPIC TEMPLATE: verifier quality may matter more than generation strength"},
                    {"title": "TOPIC TEMPLATE: proof assistants are the wrong leaked topic"},
                ],
                "experiment_blueprints": [
                    {
                        "title": "TOPIC TEMPLATE: proof-plan verification smoke test",
                        "tier": "smoke_test",
                        "evaluation_metric": "verified proof steps",
                    }
                ],
            },
        )
        conn.commit()

        result = build_report_family(
            conn,
            run_id="report_family_test",
            artifact_dir=artifact_dir,
            project_root=project_root,
            products_path=project_root / "config" / "output-products.yaml",
            product_ids=("ai_daily_brief_en",),
        )

    text = (Path(result["report_dir"]) / "ai-daily-brief.en.md").read_text(encoding="utf-8")
    assert "Primary topic: Safety Runtime" in text
    assert "DiffusionGemma record-local reading focuses on latent-state transparency" in text
    assert "Record-local mechanism: compare variable transparency" in text
    assert "Can latent reasoning expose intermediate states" in text
    assert "Latent-state observability smoke test" in text
    assert "Paper full-text evidence:" in text
    assert "latent-state transparency as useful only if it improves debugging" in text
    assert "Baseline/control: token-level trace baseline" in text
    assert "Evaluation metric: state interpretability" in text
    assert "## Source Index" in text
    source_index = text.split("## Source Index", 1)[1]
    assert "Latent observability benchmark repo" in source_index
    assert "https://github.com/example/latent-observability-benchmark" in source_index
    assert "Backfill code, related papers, author comments, and failure cases before writing a stable research card." in text
    assert "TOPIC TEMPLATE" not in text
    assert "TOPIC TEMPLATE" not in text
    assert "proof-search systems" not in text


def test_research_brief_keeps_shallow_recent_items_out_of_key_developments(tmp_path: Path) -> None:
    db = tmp_path / "run.sqlite"
    init_sqlite(db)
    project_root = tmp_path
    artifact_dir = project_root / "artifacts" / "runs" / "2026-06-04" / "research_brief_gate_run"
    (project_root / "config").mkdir()
    artifact_dir.mkdir(parents=True)
    output_products_src = Path.cwd() / "config" / "output-products.yaml"
    (project_root / "config" / "output-products.yaml").write_text(output_products_src.read_text(encoding="utf-8"), encoding="utf-8")

    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _insert_source(conn, source_id="src_research_fixture", name="Research Fixture", source_type="research_page", platform="web")
        _insert_signal(
            conn,
            source_id="src_research_fixture",
            raw_id="raw_ready_research",
            norm_id="norm_ready_research",
            candidate_id="cand_ready_research",
            title="Analysis-ready research workflow signal",
            summary="This ready item has record-local evidence and should become a real research development.",
            url="https://example.com/ready-research",
            topics=["topic_research_workflow"],
            final_score=92.0,
            score_status="accepted",
            fact_status="candidate_signal",
        )
        _insert_signal(
            conn,
            source_id="src_research_fixture",
            raw_id="raw_shallow_research",
            norm_id="norm_shallow_research",
            candidate_id="cand_shallow_research",
            title="Shallow recent research headline",
            summary="This shallow headline should not be rendered as a formal 30-day research development.",
            url="https://example.com/shallow-research",
            topics=["topic_research_workflow"],
            final_score=90.0,
            score_status="accepted",
            fact_status="candidate_signal",
        )
        _insert_analysis_artifact(
            conn,
            topic_id="topic_research_workflow",
            source_event_ids=["norm_ready_research"],
            source_url="https://example.com/ready-research",
        )
        conn.commit()

        result = build_report_family(
            conn,
            run_id="report_family_test",
            artifact_dir=artifact_dir,
            project_root=project_root,
            products_path=project_root / "config" / "output-products.yaml",
            product_ids=("research_brief",),
        )

    text = (Path(result["report_dir"]) / "research-brief.zh.md").read_text(encoding="utf-8")
    key_developments = text.split("## 30-day Key Developments", 1)[1].split("## 90-day Lineage / History", 1)[0]
    assert "Analysis-ready research workflow signal" in key_developments
    assert "This ready item has record-local evidence" not in key_developments
    assert "可转化的科研问题" in key_developments
    assert "可验证假设" in key_developments
    assert "实验路径" in key_developments
    assert "Can this exact source artifact reduce recovery cost" not in key_developments
    assert "Shallow recent research headline" in key_developments
    assert "30-day Candidate Watchlist" in key_developments
    shallow_section = key_developments.split("### 30-day Candidate Watchlist", 1)[1]
    assert "Shallow recent research headline" in shallow_section
    assert "This shallow headline should not be rendered as a formal 30-day research development" not in key_developments
    assert "缺本条信息原文读取、研究问题、假设或实验蓝图" in shallow_section


def test_report_family_renders_topic_level_digest_when_record_cards_are_gated(tmp_path: Path) -> None:
    db = tmp_path / "run.sqlite"
    init_sqlite(db)
    project_root = tmp_path
    artifact_dir = project_root / "artifacts" / "runs" / "2026-06-04" / "topic_digest_report_run"
    (project_root / "config").mkdir()
    artifact_dir.mkdir(parents=True)
    output_products_src = Path.cwd() / "config" / "output-products.yaml"
    (project_root / "config" / "output-products.yaml").write_text(output_products_src.read_text(encoding="utf-8"), encoding="utf-8")

    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute(
            """
            INSERT INTO research_topics (id, title, status, priority, raw_json, created_at, updated_at)
            VALUES ('topic_agent_runtime', 'Agent Runtime', 'active', 'p0', '{}',
                    '2026-06-04T00:00:00Z', '2026-06-04T00:00:00Z')
            """
        )
        _insert_analysis_artifact(
            conn,
            topic_id="topic_agent_runtime",
            source_event_ids=["norm_topic_only"],
            source_url="https://arxiv.org/abs/2606.20529",
            extra_artifact={"record_insights": {}},
        )
        conn.commit()

        result = build_report_family(
            conn,
            run_id="report_family_test",
            artifact_dir=artifact_dir,
            project_root=project_root,
            products_path=project_root / "config" / "output-products.yaml",
            product_ids=("ai_daily_brief_obsidian_private", "research_brief"),
        )

    daily = (Path(result["report_dir"]) / "ai-daily-brief.obsidian-private.zh.md").read_text(encoding="utf-8")
    research = (Path(result["report_dir"]) / "research-brief.zh.md").read_text(encoding="utf-8")
    for text in (daily, research):
        assert "Topic Research Digests" in text or "Topic-Level Research Digests" in text
        assert "Agent 执行层" in text
        assert "这组信号" in text
        assert "可验证假设" in text
        assert "实验入口" in text
        assert "Artifact-centered agent loops can reduce recovery cost" in text
        assert "analysis artifact" not in text
        assert "record-level" not in text
        assert "Top card" not in text
        assert "Source-document chunks available" not in text
        assert "Provider:" not in text


def test_report_family_reuses_record_insight_for_duplicate_normalized_records(tmp_path: Path) -> None:
    db = tmp_path / "run.sqlite"
    init_sqlite(db)
    project_root = tmp_path
    artifact_dir = project_root / "artifacts" / "runs" / "2026-06-04" / "duplicate_record_insight_report_run"
    (project_root / "config").mkdir()
    artifact_dir.mkdir(parents=True)
    output_products_src = Path.cwd() / "config" / "output-products.yaml"
    (project_root / "config" / "output-products.yaml").write_text(output_products_src.read_text(encoding="utf-8"), encoding="utf-8")

    title = "Structuring and Tokenizing Distributed User Interest Context for Generative Recommendation"
    url = "https://arxiv.org/abs/2606.20554v1"
    high_score_url = "https://arxiv.org/abs/2606.20554v2"
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _insert_source(conn, source_id="src_arxiv_fixture", name="arXiv", source_type="paper_index", platform="web")
        _insert_signal(
            conn,
            source_id="src_arxiv_fixture",
            raw_id="raw_low_score_duplicate",
            norm_id="norm_low_score_duplicate",
            candidate_id="cand_low_score_duplicate",
            title=title,
            summary="Lower-scored duplicate with the original record insight.",
            url=url,
            topics=["topic_research_workflow"],
            final_score=70.0,
            score_status="accepted",
            fact_status="candidate_signal",
        )
        _insert_signal(
            conn,
            source_id="src_arxiv_fixture",
            raw_id="raw_high_score_duplicate",
            norm_id="norm_high_score_duplicate",
            candidate_id="cand_high_score_duplicate",
            title=title,
            summary="Higher-scored duplicate selected by dedupe.",
            url=high_score_url,
            topics=["topic_research_workflow"],
            final_score=90.0,
            score_status="accepted",
            fact_status="candidate_signal",
        )
        _insert_analysis_artifact(
            conn,
            topic_id="topic_research_workflow",
            source_event_ids=["norm_low_score_duplicate"],
            source_url=url,
            chunk_sources=[(title, url)],
        )
        conn.commit()

        result = build_report_family(
            conn,
            run_id="report_family_test",
            artifact_dir=artifact_dir,
            project_root=project_root,
            products_path=project_root / "config" / "output-products.yaml",
            product_ids=("ai_daily_brief_obsidian_private",),
        )

    text = (Path(result["report_dir"]) / "ai-daily-brief.obsidian-private.zh.md").read_text(encoding="utf-8")
    assert title in text
    assert "可验证假设" in text
    assert "record-local chunk reading" in text or "topic drift" in text
    assert "Higher-scored duplicate selected by dedupe" in text
    assert text.index(title) < text.index("## Watchlist")


def test_report_family_gates_record_without_record_level_insight(tmp_path: Path) -> None:
    db = tmp_path / "run.sqlite"
    init_sqlite(db)
    project_root = tmp_path
    artifact_dir = project_root / "artifacts" / "runs" / "2026-06-04" / "missing_record_insight_report_run"
    (project_root / "config").mkdir()
    artifact_dir.mkdir(parents=True)
    output_products_src = Path.cwd() / "config" / "output-products.yaml"
    (project_root / "config" / "output-products.yaml").write_text(output_products_src.read_text(encoding="utf-8"), encoding="utf-8")

    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _insert_source(conn, source_id="src_google_fixture", name="Google Developer Blog", source_type="official_blog", platform="web")
        _insert_signal(
            conn,
            source_id="src_google_fixture",
            raw_id="raw_google_io",
            norm_id="norm_google_io",
            candidate_id="cand_google_io",
            title="Google I/O Developer Highlights",
            summary="Developer tooling and agentic app updates.",
            url="https://blog.google/innovation-and-ai/technology/developers-tools/google-io-2026-developer-highlights/",
            topics=["topic_ai_for_science"],
            final_score=82.0,
            score_status="accepted",
            fact_status="candidate_signal",
        )
        _insert_analysis_artifact(
            conn,
            topic_id="topic_ai_for_science",
            source_event_ids=["norm_google_io"],
            source_url="https://blog.google/innovation-and-ai/technology/developers-tools/google-io-2026-developer-highlights/",
            chunk_sources=[
                (
                    "Google I/O Developer Highlights",
                    "https://blog.google/innovation-and-ai/technology/developers-tools/google-io-2026-developer-highlights/",
                )
            ],
            extra_artifact={
                "mechanism_explanation": "Topic-level proof-search systems template that must not render without record insight.",
                "research_problem_reframe": {
                    "research_question": "How can proof-search systems generalize from learned mathematical tools?"
                },
                "invention_hypotheses": [
                    {"title": "Template hypothesis one"},
                    {"title": "Template hypothesis two"},
                ],
                "experiment_blueprints": [
                    {"title": "Template experiment", "tier": "smoke_test", "evaluation_metric": "verified proof steps"}
                ],
                "record_insights": {},
            },
        )
        conn.commit()

        result = build_report_family(
            conn,
            run_id="report_family_test",
            artifact_dir=artifact_dir,
            project_root=project_root,
            products_path=project_root / "config" / "output-products.yaml",
            product_ids=("ai_daily_brief_en",),
        )

    text = (Path(result["report_dir"]) / "ai-daily-brief.en.md").read_text(encoding="utf-8")
    gate = result["quality_gate"]["summary"]
    assert "Google I/O Developer Highlights" not in text
    assert "proof-search systems" not in text
    assert gate["analysisReadySignalCount"] == 0
    assert gate["gatedWatchlistCount"] >= 1
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        task_row = conn.execute("SELECT task_json FROM exploration_tasks LIMIT 1").fetchone()
    assert task_row is not None
    payload = json.loads(task_row["task_json"])
    assert payload["event_route"] == "platform"
    assert payload["display_topic"] == "topic_agent_runtime"
    assert "official changelog/blog/API docs for this exact platform record" in payload["required_evidence"]
    assert "workflow benchmark" in " ".join(payload["success_criteria"])


def test_report_family_uses_record_fallback_for_legacy_artifact_that_drifts_from_record_domain(tmp_path: Path) -> None:
    db = tmp_path / "run.sqlite"
    init_sqlite(db)
    project_root = tmp_path
    artifact_dir = project_root / "artifacts" / "runs" / "2026-06-04" / "legacy_drift_report_run"
    (project_root / "config").mkdir()
    artifact_dir.mkdir(parents=True)
    output_products_src = Path.cwd() / "config" / "output-products.yaml"
    (project_root / "config" / "output-products.yaml").write_text(output_products_src.read_text(encoding="utf-8"), encoding="utf-8")

    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _insert_source(conn, source_id="src_google_fixture", name="Google Developer Blog", source_type="official_blog", platform="web")
        _insert_signal(
            conn,
            source_id="src_google_fixture",
            raw_id="raw_google_dev_legacy",
            norm_id="norm_google_dev_legacy",
            candidate_id="cand_google_dev_legacy",
            title="Google I/O 2026 Developer Highlights",
            summary="Gemini 3.5 Flash, Google Antigravity, agentic developer tools, and prompt-to-production workflows.",
            url="https://blog.google/innovation-and-ai/technology/developers-tools/google-io-2026-developer-highlights/",
            topics=["topic_ai_for_science"],
            final_score=82.0,
            score_status="accepted",
            fact_status="candidate_signal",
        )
        _insert_analysis_artifact(
            conn,
            topic_id="topic_ai_for_science",
            source_event_ids=["norm_google_dev_legacy"],
            source_url="https://blog.google/innovation-and-ai/technology/developers-tools/google-io-2026-developer-highlights/",
            chunk_sources=[
                (
                    "Google I/O 2026 Developer Highlights",
                    "https://blog.google/innovation-and-ai/technology/developers-tools/google-io-2026-developer-highlights/",
                )
            ],
            extra_artifact={
                "mechanism_explanation": (
                    "Treat formal-reasoning signals as proof-search systems with theorem lemmas, proof plans, "
                    "verification traces, and proof assistant feedback; this long legacy mechanism must be ignored "
                    "for developer-platform records."
                ),
                "research_problem_reframe": {
                    "research_question": "How can proof-search systems generalize from learned mathematical tools?"
                },
                "invention_hypotheses": [
                    {"title": "Template hypothesis one"},
                    {"title": "Template hypothesis two"},
                ],
                "experiment_blueprints": [
                    {"title": "Template experiment", "tier": "smoke_test", "evaluation_metric": "verified proof steps"}
                ],
                "record_insights": {
                    "norm_google_dev_legacy": {
                        "domain_profile": {
                            "domain": "developer platform and agent runtime",
                            "learning_prerequisites": ["agent harness", "model routing", "developer workflow evals", "artifact inspection"],
                        },
                        "source_document_reading": {
                            "chunk_count": 1,
                            "document_count": 1,
                            "primary_sources": [
                                {
                                    "document_id": "doc_google_dev_legacy",
                                    "title": "Google I/O 2026 Developer Highlights",
                                    "source_url": "https://blog.google/innovation-and-ai/technology/developers-tools/google-io-2026-developer-highlights/",
                                }
                            ],
                            "content_digest": "The record-local reading is about Gemini 3.5 Flash, Antigravity, agentic developer tools, and prompt-to-production workflows.",
                            "key_claims": [
                                "Google I/O developer highlights connect Gemini 3.5 Flash, Antigravity, agentic developer tools, and prompt-to-production workflows."
                            ],
                            "evidence_excerpts": [
                                {
                                    "title": "Google I/O 2026 Developer Highlights",
                                    "source_url": "https://blog.google/innovation-and-ai/technology/developers-tools/google-io-2026-developer-highlights/",
                                    "excerpt": "Gemini 3.5 Flash, Google Antigravity, agentic developer tools, and prompt-to-production workflows are the record-specific claims.",
                                }
                            ],
                        },
                        "mechanism_explanation": (
                            "Record-local mechanism: this is a developer-platform routing signal, not a proof-search signal. "
                            "The useful mechanism is whether Gemini speed, model routing, Antigravity, and cloud tooling reduce the cost of moving from prompt to production."
                        ),
                        "research_problem_reframe": {
                            "domain": "developer platform and agent runtime",
                            "research_question": "Can a prompt-to-production developer stack improve task completion and recovery compared with an IDE-only assistant?",
                            "why_this_is_research": "It can be evaluated with task completion, artifact quality, recovery success, latency, and cost.",
                        },
                        "novelty_gap_map": {
                            "gaps": ["Developer-platform announcements rarely publish task-level recovery and cost metrics."],
                            "ignored_variables": ["tool permission failures", "artifact loss", "human correction cost"],
                        },
                        "method_transfer_candidates": [
                            {
                                "target_domain": "personal research OS",
                                "how_to_try": "Run the same evidence-to-report task with and without model routing and artifact recovery.",
                            }
                        ],
                        "invention_hypotheses": [
                            {
                                "title": "Prompt-to-production stacks are only useful if they preserve inspectable artifacts.",
                                "claim": "The benefit should appear as lower recovery cost and fewer missing artifacts, not just faster generation.",
                            }
                        ],
                            "experiment_blueprints": [
                                {
                                    "tier": "smoke_test",
                                    "title": "Developer-agent workflow routing smoke test",
                                "dataset": "A small suite of app-building and report-generation tasks with saved artifacts.",
                                "minimal_experiment": "Run one task with a fixed model and one with model routing, then compare artifact quality and recovery success.",
                                "evaluation_metric": "task completion rate, latency/cost, artifact quality, recovery success, and human correction cost",
                                    "falsification_criteria": "Routing does not improve completion, quality, or recovery over the fixed-model baseline.",
                                }
                            ],
                            "personal_research_fit": {
                                "why_it_matters_for_user": "This directly informs how GetInformation should route CPA, Gemini, and local tools while preserving inspectable artifacts.",
                                "study_path": ["agent routing evals", "artifact recovery metrics", "developer workflow benchmarks"],
                            },
                            "next_build_tasks": [
                                {
                                    "task_type": "workflow_eval",
                                    "title": "Build a prompt-to-production artifact recovery benchmark",
                                    "status": "candidate",
                                }
                            ],
                            "failure_modes": [
                                {"mode": "platform_announcement_without_eval", "description": "The update may not improve real workflows without evidence from task-level evals."}
                            ],
                        "next_exploration_tasks": [
                            {
                                "query": "Google Antigravity Gemini developer workflow benchmark model routing failure recovery",
                                "rationale": "Find evals, changelogs, and developer reports for this exact platform signal.",
                            }
                        ],
                    }
                },
            },
        )
        conn.commit()

        result = build_report_family(
            conn,
            run_id="report_family_test",
            artifact_dir=artifact_dir,
            project_root=project_root,
            products_path=project_root / "config" / "output-products.yaml",
            product_ids=("ai_daily_brief_en",),
        )

    text = (Path(result["report_dir"]) / "ai-daily-brief.en.md").read_text(encoding="utf-8")
    gate = result["quality_gate"]["summary"]
    assert "Google I/O 2026 Developer Highlights" in text
    assert "Primary topic: Agent Runtime" in text
    assert "Developer-agent workflow routing smoke test" in text
    assert "prompt-to-production" in text or "developer platform" in text
    assert "proof-search systems" not in text
    assert "backfill this exact record" not in text
    assert "first verify whether this record has a paper" not in text
    assert "Reproduce one baseline claim" not in text
    assert "这不是论文谱系本身" not in text
    assert "Agent 执行层" not in text
    assert gate["analysisReadySignalCount"] == 1


def test_research_brief_builds_theme_from_publications_without_readme_language(tmp_path: Path) -> None:
    db = tmp_path / "run.sqlite"
    init_sqlite(db)
    project_root = tmp_path
    artifact_dir = project_root / "artifacts" / "runs" / "2026-06-04" / "publication_theme_report_run"
    (project_root / "config").mkdir()
    artifact_dir.mkdir(parents=True)
    output_products_src = Path.cwd() / "config" / "output-products.yaml"
    (project_root / "config" / "output-products.yaml").write_text(output_products_src.read_text(encoding="utf-8"), encoding="utf-8")

    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute(
            """
            INSERT INTO publications (id, entity_id, title, canonical_url, pdf_url, venue, published_at, doi, arxiv_id, raw_json)
            VALUES ('pub_runtime', NULL, 'Deontic Policies for Runtime Governance of Agentic AI Systems',
                    'https://arxiv.org/abs/2606.19464', 'https://arxiv.org/pdf/2606.19464',
                    'arXiv', '2026-06-20', NULL, '2606.19464', ?)
            """,
            (
                json.dumps(
                    {
                        "summary": (
                            "Autonomous agentic AI systems driven by Large Language Models introduce security, privacy, "
                            "and compliance challenges because an agent can invoke tools, manipulate data, install software, "
                            "and coordinate with peer agents across organizational boundaries. The paper proposes policy "
                            "governance mechanisms for runtime control and audit."
                        ),
                        "authors": ["Anupam Joshi", "Tim Finin", "Karuna Pande Joshi", "Lalana Kagal"],
                        "topic_ids": ["topic_agent_runtime", "topic_safety_runtime"],
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        conn.commit()

        result = build_report_family(
            conn,
            run_id="report_family_test",
            artifact_dir=artifact_dir,
            project_root=project_root,
            products_path=project_root / "config" / "output-products.yaml",
            product_ids=("research_brief",),
        )
        task = conn.execute(
            """
            SELECT task_type, status, priority, privacy_scope, query, task_json
            FROM exploration_tasks
            WHERE task_type='paper_fulltext_backfill'
            """
        ).fetchone()

    text = (Path(result["report_dir"]) / "research-brief.zh.md").read_text(encoding="utf-8")
    gate = result["quality_gate"]
    assert "Agent 执行层：1 条相关信号" in text
    assert "论文阅读入口" in text
    assert "Deontic Policies for Runtime Governance of Agentic AI Systems" in text
    assert "它是否让 agent 在长任务里更可靠" in text
    assert "## Candidate Paper Queue" in text
    assert "当前没有通过全文 chunk 门的 Key Paper" in text
    assert "补齐前不写成长篇论文讲解" in text
    assert "#### 当前已知内容" not in text
    assert "#### Abstract 里的具体研究问题" not in text
    assert "工具、操作数据、安装软件" in text
    assert "runtime 级别的允许、禁止、义务、审计和冲突处理机制" in text
    assert "#### 机制线索和实验对象" not in text
    assert "tool invocation、data manipulation、software installation" not in text
    assert "#### 可执行复现入口" not in text
    assert "违规动作拦截率" not in text
    assert "#### 当前证据边界" not in text
    assert "#### 下一轮深挖要补齐" not in text
    assert "不把它包装成完整论文讲解" not in text
    assert "analysis-first gate" not in text
    assert "方法和机制怎么读" not in text
    assert "1 天 smoke test / 1 周复现实验" not in text
    assert "没有主题通过 research artifact 深度门" not in text
    assert task is not None
    assert task["status"] == "queued"
    assert task["priority"] == "p0"
    assert task["privacy_scope"] == "public"
    assert "fulltext" in task["query"]
    payload = json.loads(task["task_json"])
    assert payload["generated_by"] == "report-promotion-gate-v1"
    assert payload["origin_run_id"] == "report_family_test"
    assert payload["publication"]["publication_id"] == "pub_runtime"
    assert "paper_walkthrough" in " ".join(payload["success_criteria"])
    assert gate["summary"]["paperFulltextBackfillTaskCount"] == 1
    assert gate["repairExecutionPlan"]["paperFulltextBackfillCount"] == 1
    assert gate["repairExecutionPlan"]["taskTypeCounts"]["paper_fulltext_backfill"] == 1


def test_research_brief_uses_publication_document_chunks_before_fulltext_backfill(tmp_path: Path) -> None:
    db = tmp_path / "run.sqlite"
    init_sqlite(db)
    project_root = tmp_path
    artifact_dir = project_root / "artifacts" / "runs" / "2026-06-04" / "publication_chunk_report_run"
    (project_root / "config").mkdir()
    artifact_dir.mkdir(parents=True)
    output_products_src = Path.cwd() / "config" / "output-products.yaml"
    (project_root / "config" / "output-products.yaml").write_text(output_products_src.read_text(encoding="utf-8"), encoding="utf-8")

    fulltext = (
        "Abstract. Autonomous agentic AI systems driven by Large Language Models introduce governance challenges "
        "because agents can invoke tools, manipulate data, install software, and coordinate with peer agents. "
        "Method. The paper proposes a deontic runtime policy layer that represents permissions, prohibitions, "
        "obligations, conflict resolution, and audit evidence during tool execution. "
        "Evaluation. The authors evaluate policy enforcement on compliant tasks, prohibited tool-use tasks, "
        "missing-audit tasks, and cross-organizational coordination cases, comparing runtime governance against "
        "plain access control baselines. Limitation. The approach still needs broader organizational deployments, "
        "more adversarial policy conflicts, and measurements of false blocks and missed violations."
    )
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute(
            """
            INSERT INTO publications (id, entity_id, title, canonical_url, pdf_url, venue, published_at, doi, arxiv_id, raw_json)
            VALUES ('pub_runtime', NULL, 'Deontic Policies for Runtime Governance of Agentic AI Systems',
                    'https://arxiv.org/abs/2606.19464', 'https://arxiv.org/pdf/2606.19464',
                    'arXiv', '2026-06-20', NULL, '2606.19464', ?)
            """,
            (
                json.dumps(
                    {
                        "summary": "Autonomous agentic AI systems introduce governance challenges for tool-using agents.",
                        "authors": ["Anupam Joshi", "Tim Finin", "Karuna Pande Joshi", "Lalana Kagal"],
                        "topic_ids": ["topic_agent_runtime", "topic_safety_runtime"],
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        conn.execute(
            """
            INSERT INTO source_documents
              (id, normalized_event_id, raw_event_id, source_url, title, source_type, privacy_scope,
               license_status, extraction_method, original_artifact_id, original_path, raw_json, created_at, updated_at)
            VALUES ('doc_pub_runtime', NULL, NULL, 'https://arxiv.org/abs/2606.19464',
                    'Deontic Policies for Runtime Governance of Agentic AI Systems', 'paper_fulltext',
                    'public', 'private_review_required', 'fixture_fulltext', NULL, NULL, '{}', 'now', 'now')
            """
        )
        conn.execute(
            """
            INSERT INTO document_chunks
              (id, document_id, chunk_index, block_ids_json, text, char_count, content_hash, raw_json, created_at)
            VALUES ('chunk_pub_runtime_0', 'doc_pub_runtime', 0, '[]', ?, ?, 'hash', '{}', 'now')
            """,
            (fulltext, len(fulltext)),
        )
        conn.commit()

        result = build_report_family(
            conn,
            run_id="report_family_test",
            artifact_dir=artifact_dir,
            project_root=project_root,
            products_path=project_root / "config" / "output-products.yaml",
            product_ids=("research_brief",),
        )
        task_count = conn.execute(
            "SELECT COUNT(*) FROM exploration_tasks WHERE task_type='paper_fulltext_backfill'"
        ).fetchone()[0]
        deepening_task = conn.execute(
            """
            SELECT task_type, status, priority, privacy_scope, task_json
            FROM exploration_tasks
            WHERE task_type='paper_lineage_backfill'
            """
        ).fetchone()

    text = (Path(result["report_dir"]) / "research-brief.zh.md").read_text(encoding="utf-8")
    gate = result["quality_gate"]
    assert "#### 全文 chunk 读取" in text
    assert "deontic runtime policy layer" in text
    assert "permissions, prohibitions, obligations" in text
    assert "#### 从全文进入论文讲解" in text
    assert "plain access control baselines" in text
    assert "false blocks and missed violations" in text
    assert "#### chunk-grounded 复现实验" in text
    assert "policy 冲突" in text or "policy conflict" in text
    assert task_count == 0
    assert gate["summary"]["paperFulltextBackfillTaskCount"] == 0
    assert gate["repairExecutionPlan"]["paperFulltextBackfillCount"] == 0
    assert deepening_task is not None
    assert deepening_task["status"] == "queued"
    assert deepening_task["priority"] == "p0"
    assert deepening_task["privacy_scope"] == "public"
    payload = json.loads(deepening_task["task_json"])
    assert payload["reason"] == "research_brief_publication_has_fulltext_needs_lineage_reproduction"
    assert payload["source_document_chunks"][0]["chunk_id"] == "chunk_pub_runtime_0"
    assert "paper_lineage" in " ".join(payload["success_criteria"])
    assert "reproduction_plan" in " ".join(payload["success_criteria"])
    assert gate["summary"]["paperLineageBackfillTaskCount"] == 1
    assert gate["repairExecutionPlan"]["paperLineageBackfillCount"] == 1


def test_research_brief_does_not_treat_readme_chunk_as_publication_fulltext(tmp_path: Path) -> None:
    db = tmp_path / "run.sqlite"
    init_sqlite(db)
    project_root = tmp_path
    artifact_dir = project_root / "artifacts" / "runs" / "2026-06-04" / "publication_readme_report_run"
    (project_root / "config").mkdir()
    artifact_dir.mkdir(parents=True)
    output_products_src = Path.cwd() / "config" / "output-products.yaml"
    (project_root / "config" / "output-products.yaml").write_text(output_products_src.read_text(encoding="utf-8"), encoding="utf-8")

    readme_text = (
        "# README\n\n"
        "Getting started with the demo repository.\n\n"
        "Installation\n\n"
        "pip install demo-package\n\n"
        "Quickstart\n\n"
        "Run `demo --help` to see CLI options.\n\n"
        "Usage\n\n"
        "This repository contains examples and setup instructions for users.\n\n"
        "License\n\nMIT."
    )
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute(
            """
            INSERT INTO publications (id, entity_id, title, canonical_url, pdf_url, venue, published_at, doi, arxiv_id, raw_json)
            VALUES ('pub_runtime', NULL, 'Deontic Policies for Runtime Governance of Agentic AI Systems',
                    'https://arxiv.org/abs/2606.19464', 'https://arxiv.org/pdf/2606.19464',
                    'arXiv', '2026-06-20', NULL, '2606.19464', ?)
            """,
            (
                json.dumps(
                    {
                        "summary": "Autonomous agentic AI systems introduce governance challenges for tool-using agents.",
                        "authors": ["Anupam Joshi", "Tim Finin", "Karuna Pande Joshi", "Lalana Kagal"],
                        "topic_ids": ["topic_agent_runtime", "topic_safety_runtime"],
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        conn.execute(
            """
            INSERT INTO source_documents
              (id, normalized_event_id, raw_event_id, source_url, title, source_type, privacy_scope,
               license_status, extraction_method, original_artifact_id, original_path, raw_json, created_at, updated_at)
            VALUES ('doc_pub_runtime', NULL, NULL, 'https://github.com/example/demo#readme',
                    'Deontic Policies Demo README', 'github_readme',
                    'public', 'private_review_required', 'fixture_readme', NULL, NULL, '{}', 'now', 'now')
            """
        )
        conn.execute(
            """
            INSERT INTO document_chunks
              (id, document_id, chunk_index, block_ids_json, text, char_count, content_hash, raw_json, created_at)
            VALUES ('chunk_pub_runtime_0', 'doc_pub_runtime', 0, '[]', ?, ?, 'hash', '{}', 'now')
            """,
            (readme_text, len(readme_text)),
        )
        conn.commit()

        result = build_report_family(
            conn,
            run_id="report_family_test",
            artifact_dir=artifact_dir,
            project_root=project_root,
            products_path=project_root / "config" / "output-products.yaml",
            product_ids=("research_brief",),
        )
        task_count = conn.execute(
            "SELECT COUNT(*) FROM exploration_tasks WHERE task_type='paper_fulltext_backfill'"
        ).fetchone()[0]

    text = (Path(result["report_dir"]) / "research-brief.zh.md").read_text(encoding="utf-8")
    assert "#### 全文 chunk 读取" not in text
    assert "pip install demo-package" not in text
    assert "补齐前不写成长篇论文讲解" in text
    assert task_count == 1


def test_research_brief_does_not_treat_arxiv_abstract_page_as_fulltext(tmp_path: Path) -> None:
    db = tmp_path / "run.sqlite"
    init_sqlite(db)
    project_root = tmp_path
    artifact_dir = project_root / "artifacts" / "runs" / "2026-06-04" / "publication_abstract_page_report_run"
    (project_root / "config").mkdir()
    artifact_dir.mkdir(parents=True)
    output_products_src = Path.cwd() / "config" / "output-products.yaml"
    (project_root / "config" / "output-products.yaml").write_text(output_products_src.read_text(encoding="utf-8"), encoding="utf-8")

    abstract_page_text = (
        "# How Transparent is DiffusionGemma?\n"
        "https://arxiv.org/abs/2606.20560v1\n"
        "LLM reasoning transparency is a critical affordance for understanding model decisions, mitigating misuse and "
        "misalignment, and debugging surprising model behaviors. However, DiffusionGemma performs a larger fraction of "
        "its computation in a continuous latent space; does this make its reasoning less transparent? "
        "Author: Joshua Engels Author: Callum McDougall Author: Bilal Chughtai"
    )
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute(
            """
            INSERT INTO publications (id, entity_id, title, canonical_url, pdf_url, venue, published_at, doi, arxiv_id, raw_json)
            VALUES ('pub_diffusiongemma', NULL, 'How Transparent is DiffusionGemma?',
                    'https://arxiv.org/abs/2606.20560v1', 'https://arxiv.org/pdf/2606.20560v1',
                    'arXiv', '2026-06-20', NULL, '2606.20560', ?)
            """,
            (
                json.dumps(
                    {
                        "summary": "DiffusionGemma raises a latent-state transparency question.",
                        "authors": ["Joshua Engels", "Callum McDougall", "Bilal Chughtai"],
                        "topic_ids": ["topic_formal_reasoning"],
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        conn.execute(
            """
            INSERT INTO source_documents
              (id, normalized_event_id, raw_event_id, source_url, title, source_type, privacy_scope,
               license_status, extraction_method, original_artifact_id, original_path, raw_json, created_at, updated_at)
            VALUES ('doc_abs_page', NULL, NULL, 'https://arxiv.org/abs/2606.20560v1',
                    'How Transparent is DiffusionGemma?', 'paper_abstract_page',
                    'public', 'private_review_required', 'fixture_arxiv_abs', NULL, NULL, '{}', 'now', 'now')
            """
        )
        conn.execute(
            """
            INSERT INTO document_chunks
              (id, document_id, chunk_index, block_ids_json, text, char_count, content_hash, raw_json, created_at)
            VALUES ('chunk_abs_page_0', 'doc_abs_page', 0, '[]', ?, ?, 'hash', '{}', 'now')
            """,
            (abstract_page_text, len(abstract_page_text)),
        )
        conn.commit()

        result = build_report_family(
            conn,
            run_id="report_family_test",
            artifact_dir=artifact_dir,
            project_root=project_root,
            products_path=project_root / "config" / "output-products.yaml",
            product_ids=("research_brief",),
        )
        task_count = conn.execute(
            "SELECT COUNT(*) FROM exploration_tasks WHERE task_type='paper_fulltext_backfill'"
        ).fetchone()[0]

    text = (Path(result["report_dir"]) / "research-brief.zh.md").read_text(encoding="utf-8")
    assert "#### 全文 chunk 读取" not in text
    assert "## Candidate Paper Queue" in text
    assert "补齐前不写成长篇论文讲解" in text
    assert task_count == 1
    assert result["quality_gate"]["summary"]["paperFulltextBackfillTaskCount"] == 1
