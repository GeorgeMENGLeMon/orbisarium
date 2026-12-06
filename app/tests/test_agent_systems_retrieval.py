from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from getinfo.intelligence.agent_systems_retrieval import (
    build_agent_systems_branch_pack,
    project_agent_systems_branch_pack_to_topic,
)
from getinfo.storage.sqlite_capsule import init_sqlite


ROOT = Path(__file__).resolve().parents[1]


def _add_grounded_work(
    conn: sqlite3.Connection,
    *,
    suffix: str,
    title: str,
    summary: str,
    text: str,
    extra_texts: tuple[str, ...] = (),
) -> None:
    now = "2026-08-24T00:00:00Z"
    url = f"https://example.com/{suffix}"
    conn.execute(
        """
        INSERT INTO expert_corpus_documents
          (id, lens_id, source_person_id, source_id, source_url, document_type,
           trust_tier, title, abstract_or_summary, text_chunk_ref,
           citation_metadata_json, raw_json, created_at, updated_at)
        VALUES (?, 'agent_trajectory_react_lens', 'person_shunyu_yao', ?, ?,
                'paper', 'primary', ?, ?, NULL, '{}', ?, ?, ?)
        """,
        (
            f"expert_{suffix}",
            f"source_{suffix}",
            url,
            title,
            summary,
            json.dumps(
                {
                    "identity_gate_status": "verified",
                    "method_evidence_eligible": True,
                }
            ),
            now,
            now,
        ),
    )
    conn.execute(
        """
        INSERT INTO source_documents
          (id, normalized_event_id, raw_event_id, source_url, title, source_type,
           privacy_scope, license_status, extraction_method, original_artifact_id,
           original_path, raw_json, created_at, updated_at)
        VALUES (?, ?, NULL, ?, ?, 'paper', 'public', 'metadata_only',
                'fixture', NULL, NULL, '{}', ?, ?)
        """,
        (f"document_{suffix}", f"event_{suffix}", url, title, now, now),
    )
    conn.execute(
        """
        INSERT INTO document_chunks
          (id, document_id, chunk_index, block_ids_json, text, char_count,
           content_hash, raw_json, created_at)
        VALUES (?, ?, 0, '[]', ?, ?, NULL, '{}', ?)
        """,
        (f"chunk_{suffix}", f"document_{suffix}", text, len(text), now),
    )
    for index, extra_text in enumerate(extra_texts, start=1):
        conn.execute(
            """
            INSERT INTO document_chunks
              (id, document_id, chunk_index, block_ids_json, text, char_count,
               content_hash, raw_json, created_at)
            VALUES (?, ?, ?, '[]', ?, ?, NULL, '{}', ?)
            """,
            (
                f"chunk_{suffix}_{index}",
                f"document_{suffix}",
                index,
                extra_text,
                len(extra_text),
                now,
            ),
        )


def test_branch_pack_does_not_use_generic_related_work_to_fake_coverage(
    tmp_path: Path,
) -> None:
    db_path = init_sqlite(tmp_path / "retrieval.sqlite")
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    _add_grounded_work(
        conn,
        suffix="react",
        title="ReAct: Synergizing Reasoning and Acting in Language Models",
        summary="Interleaved reasoning and tool use.",
        text="ReAct alternates thought, action, and grounded observation on HotpotQA.",
        extra_texts=("ReAct reports tool-use and reasoning ablations.",),
    )
    _add_grounded_work(
        conn,
        suffix="tree_of_thoughts",
        title="Tree of Thoughts: Deliberate Problem Solving with Language Models",
        summary="Tree search and deliberate reasoning provide a planning baseline.",
        text="Tree of Thoughts explores multiple reasoning paths before selection.",
        extra_texts=("The method compares search strategies and reasoning baselines.",),
    )
    _add_grounded_work(
        conn,
        suffix="tau_bench",
        title="tau-bench: Tool-Agent-User Interaction in Real-World Domains",
        summary="A benchmark for tool use and environment interaction.",
        text="tau-bench evaluates tool calls and grounded environment state.",
        extra_texts=("The benchmark exposes policy and reliability failures.",),
    )
    _add_grounded_work(
        conn,
        suffix="reflexion",
        title="Reflexion: Language Agents with Verbal Reinforcement Learning",
        summary="An episodic memory and reflection loop corrects later trajectories.",
        text="Reflection is evaluated causally against a no-memory baseline.",
        extra_texts=("Reflexion studies self-improvement through episodic feedback.",),
    )
    _add_grounded_work(
        conn,
        suffix="coala",
        title="Cognitive Architectures for Language Agents",
        summary="A memory and context architecture for language agents.",
        text="CoALA separates working, episodic, semantic, and procedural memory.",
        extra_texts=("The architecture organizes reflection and context retrieval.",),
    )
    _add_grounded_work(
        conn,
        suffix="second_half",
        title="The Second Half: Learning and Self-Improving Agents",
        summary="Agent learning should optimize outcomes in real environments.",
        text="The essay reframes evaluation as learning from deployment outcomes.",
        extra_texts=("Self-improvement requires outcome-grounded feedback loops.",),
    )
    _add_grounded_work(
        conn,
        suffix="generic",
        title="A General Survey of Language Agents",
        summary="A broad survey.",
        text=(
            "Related work briefly lists multi-agent debate, GUI agents, robotics, "
            "world models, memory, safety, evaluation, and self-improvement."
        ),
    )
    conn.commit()

    result = build_agent_systems_branch_pack(
        conn,
        lens_id="agent_trajectory_react_lens",
        ontology_path=ROOT / "config" / "agent-systems-ontology.yaml",
        artifact_dir=tmp_path / "artifacts",
        queue_gap_tasks=True,
    )

    coverage = {item["branch_id"]: item for item in result["branchCoverage"]}
    assert coverage["reasoning_and_planning"]["status"] == "covered"
    assert coverage["tool_use_and_environment_interaction"]["status"] == "covered"
    assert coverage["memory_reflection_and_context"]["status"] == "covered"
    assert coverage["learning_and_self_improvement"]["status"] == "covered"
    assert coverage["multi_agent_coordination"]["status"] == "gap"
    assert coverage["embodied_and_world_agents"]["status"] == "gap"
    assert "chunk_generic" not in coverage["multi_agent_coordination"]["chunk_ids"]
    assert "chunk_generic" not in coverage["embodied_and_world_agents"]["chunk_ids"]
    assert result["status"] == "partial"
    assert result["queuedGapTaskCount"] == result["gapBranchCount"]
    assert conn.execute(
        "SELECT COUNT(*) FROM exploration_tasks WHERE task_type='agent_systems_branch_backfill'"
    ).fetchone()[0] == result["gapBranchCount"]
    gap_payloads = [
        json.loads(row[0])
        for row in conn.execute(
            "SELECT task_json FROM exploration_tasks WHERE task_type='agent_systems_branch_backfill'"
        ).fetchall()
    ]
    assert all(payload["source_records"] for payload in gap_payloads)
    assert all(
        record.get("url")
        for payload in gap_payloads
        for record in payload["source_records"]
    )
    assert Path(result["artifactPath"]).exists()
    conn.close()


def test_branch_pack_reserves_minimum_diverse_evidence_per_covered_branch(
    tmp_path: Path,
) -> None:
    db_path = init_sqlite(tmp_path / "fairness.sqlite")
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    cases = {
        "reasoning": ("Tree of Thoughts Planning", "tree search planning"),
        "tools": ("Tool Use and Environment Interaction", "function calling tools"),
        "memory": ("Memory Reflection and Context", "episodic memory reflection"),
        "multi": ("Multi-Agent Coordination and Debate", "multi-agent debate voting"),
        "gui": ("Computer-Using GUI Agents", "browser interface navigation"),
        "world": ("Embodied World Agents", "robotics world models spatial intelligence"),
        "eval": ("Agent Evaluation Reliability and Safety", "trajectory evaluation safety"),
        "learn": ("Agent Learning and Self-Improvement", "skill learning self-improvement"),
    }
    for suffix, (title, text) in cases.items():
        for variant in ("primary", "contrast"):
            _add_grounded_work(
                conn,
                suffix=f"{suffix}_{variant}",
                title=f"{title} {variant}",
                summary=text,
                text=text,
                extra_texts=(f"{text} benchmark ablation {variant}",),
            )
    conn.commit()

    result = build_agent_systems_branch_pack(
        conn,
        lens_id="agent_trajectory_react_lens",
        ontology_path=ROOT / "config" / "agent-systems-ontology.yaml",
        artifact_dir=tmp_path / "artifacts",
        max_total_chunks=8,
        max_chunks_per_branch=4,
    )

    assert result["status"] == "pass"
    assert result["coveredBranchCount"] == 8
    assert len(result["selectedChunkIds"]) == 32
    assert result["budgetExpandedForMinimums"] is True
    assert all(len(item["chunk_ids"]) == 4 for item in result["branchCoverage"])
    assert all(len(item["document_ids"]) >= 2 for item in result["branchCoverage"])
    conn.close()


def test_branch_pack_selects_a_second_document_before_repeating_top_document(
    tmp_path: Path,
) -> None:
    db_path = init_sqlite(tmp_path / "diversity.sqlite")
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    _add_grounded_work(
        conn,
        suffix="tot_primary",
        title="Tree of Thoughts: Deliberate Problem Solving with Language Models",
        summary="Tree of Thoughts reasoning planning search deliberate problem solving.",
        text="Tree of Thoughts reasoning planning search path one.",
        extra_texts=(
            "Tree of Thoughts reasoning planning search path two.",
            "Tree of Thoughts reasoning planning search path three.",
            "Tree of Thoughts reasoning planning search path four.",
        ),
    )
    _add_grounded_work(
        conn,
        suffix="planning_contrast",
        title="Reasoning and Planning Ablation",
        summary="A contrasting planning baseline.",
        text="This reasoning study falsifies a planning advantage against a baseline.",
    )
    conn.commit()

    result = build_agent_systems_branch_pack(
        conn,
        lens_id="agent_trajectory_react_lens",
        ontology_path=ROOT / "config" / "agent-systems-ontology.yaml",
        artifact_dir=tmp_path / "artifacts",
        max_total_chunks=4,
        max_chunks_per_branch=4,
    )

    reasoning = next(
        item
        for item in result["branchCoverage"]
        if item["branch_id"] == "reasoning_and_planning"
    )
    assert reasoning["status"] == "covered"
    assert set(reasoning["document_ids"]) == {
        "document_tot_primary",
        "document_planning_contrast",
    }
    conn.close()


def test_completed_gap_task_is_requeued_when_branch_remains_uncovered(
    tmp_path: Path,
) -> None:
    db_path = init_sqlite(tmp_path / "stale-gap-task.sqlite")
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    _add_grounded_work(
        conn,
        suffix="multiagent_only",
        title="Multi-Agent Coordination and Debate",
        summary="Multi-agent debate and coordination.",
        text="Multiple agents debate before voting on a shared answer.",
        extra_texts=(
            "The multi-agent protocol repeats debate across rounds.",
            "Coordination failures arise from correlated agents.",
            "Ablations compare debate and direct voting.",
        ),
    )
    conn.commit()

    first = build_agent_systems_branch_pack(
        conn,
        lens_id="agent_trajectory_react_lens",
        ontology_path=ROOT / "config" / "agent-systems-ontology.yaml",
        artifact_dir=tmp_path / "first",
        queue_gap_tasks=True,
    )
    multi_task_id = next(
        task_id
        for task_id in first["queuedGapTaskIds"]
        if conn.execute(
            "SELECT task_json FROM exploration_tasks WHERE id=?", (task_id,)
        ).fetchone()[0].find('"ontology_branch_id": "multi_agent_coordination"') >= 0
    )
    conn.execute(
        "UPDATE exploration_tasks SET status='completed' WHERE id=?",
        (multi_task_id,),
    )
    conn.commit()

    second = build_agent_systems_branch_pack(
        conn,
        lens_id="agent_trajectory_react_lens",
        ontology_path=ROOT / "config" / "agent-systems-ontology.yaml",
        artifact_dir=tmp_path / "second",
        queue_gap_tasks=True,
    )

    multi = next(
        item
        for item in second["branchCoverage"]
        if item["branch_id"] == "multi_agent_coordination"
    )
    task_status = conn.execute(
        "SELECT status FROM exploration_tasks WHERE id=?", (multi_task_id,)
    ).fetchone()[0]
    assert multi["status"] == "gap"
    assert task_status == "queued"
    conn.close()


def test_branch_pack_projection_materializes_selected_documents_as_topic_evidence(
    tmp_path: Path,
) -> None:
    db_path = init_sqlite(tmp_path / "projection.sqlite")
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        INSERT INTO research_topics
          (id, title, status, priority, main_window_days, deep_window_days,
           extended_window_days, raw_json, created_at, updated_at)
        VALUES ('topic_agent_systems', 'Agent Systems', 'active', 'p0', 30, 90,
                150, '{}', '2026-08-24T00:00:00Z', '2026-08-24T00:00:00Z')
        """
    )
    _add_grounded_work(
        conn,
        suffix="react_projection",
        title="ReAct: Synergizing Reasoning and Acting in Language Models",
        summary="Interleaved reasoning and tool use.",
        text="ReAct alternates thought, action, and grounded observation on HotpotQA.",
        extra_texts=("ReAct reports tool-use and reasoning ablations.",),
    )
    conn.commit()
    branch_pack = build_agent_systems_branch_pack(
        conn,
        lens_id="agent_trajectory_react_lens",
        ontology_path=ROOT / "config" / "agent-systems-ontology.yaml",
        artifact_dir=tmp_path / "artifacts",
        queue_gap_tasks=False,
    )

    first = project_agent_systems_branch_pack_to_topic(
        conn,
        topic_id="topic_agent_systems",
        run_id="subject_run",
        branch_pack=branch_pack,
    )
    second = project_agent_systems_branch_pack_to_topic(
        conn,
        topic_id="topic_agent_systems",
        run_id="subject_run",
        branch_pack=branch_pack,
    )

    rows = conn.execute(
        """
        SELECT evidence_type, ref_id, evidence_url, strength, layer, privacy_level,
               raw_json
        FROM topic_evidence
        WHERE topic_id='topic_agent_systems'
        """
    ).fetchall()
    assert first["projected_document_count"] == 1
    assert second["projected_document_count"] == 0
    assert first["selected_chunk_count"] == 2
    assert len(rows) == 1
    assert rows[0]["evidence_type"] == "agent_systems_branch_document"
    assert rows[0]["ref_id"] == "event_react_projection"
    assert rows[0]["evidence_url"] == "https://example.com/react_projection"
    assert rows[0]["strength"] == 95.0
    assert rows[0]["layer"] == "fact"
    assert rows[0]["privacy_level"] == "public"
    raw = json.loads(rows[0]["raw_json"])
    assert raw["projection"] == "agent_systems_branch_pack"
    assert raw["run_id"] == "subject_run"
    assert raw["document_id"] == "document_react_projection"
    assert set(raw["selected_chunk_ids"]) == {
        "chunk_react_projection",
        "chunk_react_projection_1",
    }
    assert "reasoning_and_planning" in raw["branch_ids"]
    assert "tool_use_and_environment_interaction" in raw["branch_ids"]
    assert len(raw["branch_pack_sha256"]) == 64
    conn.close()


def test_branch_pack_projection_rejects_a_chunk_bound_to_another_document(
    tmp_path: Path,
) -> None:
    db_path = init_sqlite(tmp_path / "projection-tamper.sqlite")
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        INSERT INTO research_topics
          (id, title, status, priority, main_window_days, deep_window_days,
           extended_window_days, raw_json, created_at, updated_at)
        VALUES ('topic_agent_systems', 'Agent Systems', 'active', 'p0', 30, 90,
                150, '{}', '2026-08-24T00:00:00Z', '2026-08-24T00:00:00Z')
        """
    )
    _add_grounded_work(
        conn,
        suffix="react_tamper",
        title="ReAct: Synergizing Reasoning and Acting in Language Models",
        summary="Interleaved reasoning and tool use.",
        text="ReAct alternates thought, action, and observation.",
    )
    _add_grounded_work(
        conn,
        suffix="other_tamper",
        title="Unrelated Grounded Work",
        summary="A separate source.",
        text="A separate source document chunk.",
    )
    conn.commit()
    branch_pack = build_agent_systems_branch_pack(
        conn,
        lens_id="agent_trajectory_react_lens",
        ontology_path=ROOT / "config" / "agent-systems-ontology.yaml",
        artifact_dir=tmp_path / "artifacts",
        queue_gap_tasks=False,
    )
    selected = next(
        item
        for branch in branch_pack["branchCoverage"]
        for item in branch["selected"]
        if item["document_id"] == "document_react_tamper"
    )
    selected["chunk_id"] = "chunk_other_tamper"

    try:
        project_agent_systems_branch_pack_to_topic(
            conn,
            topic_id="topic_agent_systems",
            run_id="subject_run",
            branch_pack=branch_pack,
        )
    except ValueError as exc:
        assert "selected chunk does not belong to selected document" in str(exc)
    else:  # pragma: no cover - explicit fail-fast assertion
        raise AssertionError("tampered branch pack must be rejected")
    assert conn.execute("SELECT COUNT(*) FROM topic_evidence").fetchone()[0] == 0
    conn.close()
