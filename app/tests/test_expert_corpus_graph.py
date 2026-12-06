from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from getinfo.intelligence.expert_corpus_graph import project_expert_corpus_graph
from getinfo.storage.sqlite_capsule import init_sqlite


def _insert_document(
    conn: sqlite3.Connection,
    *,
    doc_id: str,
    source_url: str,
    title: str,
    identity_status: str,
    eligible: bool,
    authors: list[str],
) -> None:
    now = "2026-08-24T00:00:00Z"
    source_id = f"source_{doc_id}"
    conn.execute(
        """
        INSERT INTO sources
          (id, name, type, platform, status, tier, parent_person_id, collector, raw_json)
        VALUES (?, ?, 'paper_index', 'arxiv', 'active', 1,
                'person_shunyu_yao', 'fixture', ?)
        """,
        (
            source_id,
            title,
            json.dumps(
                {
                    "source_role": "authored_primary_paper",
                    "branch": ["papers", "agent_runtime", "tools_workflow"],
                }
            ),
        ),
    )
    conn.execute(
        """
        INSERT INTO expert_corpus_documents
          (id, lens_id, source_person_id, source_id, source_url, document_type,
           trust_tier, title, abstract_or_summary, text_chunk_ref,
           citation_metadata_json, raw_json, created_at, updated_at)
        VALUES (?, 'agent_trajectory_react_lens', 'person_shunyu_yao', ?, ?,
                'paper', 'primary', ?, 'agent trajectory benchmark', NULL,
                '{}', ?, ?, ?)
        """,
        (
            doc_id,
            source_id,
            source_url,
            title,
            json.dumps(
                {
                    "identity_gate_status": identity_status,
                    "method_evidence_eligible": eligible,
                    "result": {"raw": {"authors": authors}},
                }
            ),
            now,
            now,
        ),
    )
    source_doc_id = f"source_document_{doc_id}"
    conn.execute(
        """
        INSERT INTO source_documents
          (id, normalized_event_id, raw_event_id, source_url, title, source_type,
           privacy_scope, license_status, extraction_method, original_artifact_id,
           original_path, raw_json, created_at, updated_at)
        VALUES (?, NULL, NULL, ?, ?, 'paper', 'public', 'metadata_only',
                'fixture', NULL, NULL, '{}', ?, ?)
        """,
        (source_doc_id, source_url, title, now, now),
    )
    conn.execute(
        """
        INSERT INTO document_chunks
          (id, document_id, chunk_index, block_ids_json, text, char_count,
           content_hash, raw_json, created_at)
        VALUES (?, ?, 0, '[]', ?, ?, NULL, '{}', ?)
        """,
        (
            f"chunk_{doc_id}",
            source_doc_id,
            f"{title} uses ReAct to interleave reasoning and tool actions.",
            len(title) + 57,
            now,
        ),
    )


def test_projection_builds_evidence_bound_graph_and_quarantines_collisions(
    tmp_path: Path,
) -> None:
    db_path = init_sqlite(tmp_path / "graph.sqlite")
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        INSERT INTO people (id, display_name, priority, status, trust_score, raw_json)
        VALUES ('person_shunyu_yao', 'Shunyu Yao', 'p0', 'active', 9, '{}')
        """
    )
    conn.execute(
        """
        INSERT INTO exploration_tasks
          (id, topic_id, parent_hypothesis_id, task_type, status, priority,
           privacy_scope, query, rationale, task_json, created_at, updated_at)
        VALUES ('task_shunyu', 'topic_agent_systems', NULL,
                'expert_corpus_backfill', 'completed', 'p0', 'public',
                'Shunyu Yao agent systems', 'fixture', ?,
                '2026-08-24T00:00:00Z', '2026-08-24T00:00:00Z')
        """,
        (
            json.dumps(
                {
                    "lens_id": "agent_trajectory_react_lens",
                    "person_identity": {
                        "canonical_name": "Shunyu Yao",
                        "verified_affiliations": [
                            {
                                "entity_id": "organization_openai",
                                "name": "OpenAI",
                                "relation": "researcher_at",
                                "source_url": "https://ysymyth.github.io/",
                                "confidence": 0.99,
                            }
                        ],
                    },
                }
            ),
        ),
    )
    _insert_document(
        conn,
        doc_id="doc_react",
        source_url="https://arxiv.org/abs/2210.03629",
        title="ReAct: Synergizing Reasoning and Acting in Language Models",
        identity_status="verified",
        eligible=True,
        authors=["Shunyu Yao", "Karthik Narasimhan"],
    )
    _insert_document(
        conn,
        doc_id="doc_collision",
        source_url="https://shunyuyao.com/physics-paper",
        title="Unrelated Physics Work",
        identity_status="quarantined",
        eligible=False,
        authors=["Shunyu Yao", "Unrelated Author"],
    )
    conn.commit()

    result = project_expert_corpus_graph(
        conn,
        lens_id="agent_trajectory_react_lens",
        artifact_dir=tmp_path / "artifacts",
    )

    assert result["status"] == "pass"
    assert result["trustedDocumentCount"] == 1
    assert result["quarantinedDocumentCount"] == 1
    assert result["workEntityIdsByDocument"]["doc_react"].startswith("entity_publication_")
    assert "doc_collision" not in result["workEntityIdsByDocument"]

    edges = [dict(row) for row in conn.execute("SELECT * FROM entity_edges")]
    edge_types = {row["edge_type"] for row in edges}
    assert {"authored", "coauthor", "researcher_at", "addresses"} <= edge_types
    assert any(
        row["from_entity_id"] == "person_shunyu_yao"
        and row["edge_type"] == "authored"
        for row in edges
    )
    assert any(
        row["from_entity_id"] == "person_shunyu_yao"
        and row["to_entity_id"] == "organization_openai"
        and row["edge_type"] == "researcher_at"
        for row in edges
    )
    raw_edges = [json.loads(row["raw_json"]) for row in edges]
    assert any(payload.get("evidence_document_id") == "doc_react" for payload in raw_edges)
    assert not any(payload.get("evidence_document_id") == "doc_collision" for payload in raw_edges)
    assert Path(result["artifactPath"]).exists()

    conn.close()
