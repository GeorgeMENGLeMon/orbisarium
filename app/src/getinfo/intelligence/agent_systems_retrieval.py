from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from getinfo.intelligence.agent_systems_ontology import (
    AgentSystemsBranch,
    load_agent_systems_ontology,
)
from getinfo.utils import utc_now, write_json


_STRONG_SIGNALS: dict[str, tuple[str, ...]] = {
    "reasoning_and_planning": (
        "react",
        "tree of thoughts",
        "reasoning and planning",
        "deliberate problem solving",
        "planning with verification",
    ),
    "tool_use_and_environment_interaction": (
        "tool use",
        "tool-agent",
        "environment interaction",
        "intercode",
        "swe-agent",
        "webshop",
        "react",
        "function calling",
    ),
    "memory_reflection_and_context": (
        "memory reflection",
        "episodic memory",
        "reflexion",
        "cognitive architectures",
        "context compression",
    ),
    "multi_agent_coordination": (
        "multi-agent",
        "multi agent",
        "coordination and debate",
        "agent debate",
        "ensemble voting",
        "agent societies",
    ),
    "computer_use_and_gui_agents": (
        "computer-using",
        "computer use",
        "gui agent",
        "browser agent",
        "interface navigation",
        "operator system card",
    ),
    "embodied_and_world_agents": (
        "embodied",
        "world agent",
        "world model",
        "robotics",
        "spatial intelligence",
        "physical interaction",
        "vision language action",
    ),
    "evaluation_reliability_and_safety": (
        "evaluation reliability",
        "trajectory evaluation",
        "system card",
        "swe-bench",
        "tau-bench",
        "benchmark",
        "safety eval",
    ),
    "learning_and_self_improvement": (
        "self-improvement",
        "skill learning",
        "reflexion",
        "verbal reinforcement learning",
        "experience replay",
        "automated research",
        "second half",
    ),
}


def _loads(value: object) -> dict[str, Any]:
    if isinstance(value, dict):
        return dict(value)
    try:
        parsed = json.loads(str(value or "{}"))
    except (TypeError, json.JSONDecodeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _digest(*parts: object, size: int = 20) -> str:
    payload = json.dumps(parts, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:size]


def _canonical_url(value: object) -> str:
    parsed = urlsplit(str(value or "").strip())
    path = parsed.path.rstrip("/") or "/"
    return urlunsplit((parsed.scheme.lower(), parsed.netloc.lower(), path, "", ""))


def _normalized_phrase(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "").casefold().replace("_", " ")).strip()


def _canonical_json(value: object) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def _branch_signals(branch: AgentSystemsBranch) -> tuple[str, ...]:
    values = [
        *_STRONG_SIGNALS.get(branch.id, ()),
        *branch.canonical_methods,
        *branch.benchmark_families,
    ]
    return tuple(
        dict.fromkeys(
            phrase
            for phrase in (_normalized_phrase(item) for item in values)
            if len(phrase) >= 4
        )
    )


def _matches(text: str, signals: tuple[str, ...]) -> list[str]:
    normalized = _normalized_phrase(text)
    return [signal for signal in signals if signal in normalized]


def _candidate_score(candidate: dict[str, Any], branch: AgentSystemsBranch) -> dict[str, Any]:
    signals = _branch_signals(branch)
    title_hits = _matches(str(candidate.get("title") or ""), signals)
    summary_hits = _matches(str(candidate.get("summary") or ""), signals)
    chunk_hits = _matches(str(candidate.get("text") or ""), signals)
    # A related-work paragraph may mention the whole field. It is useful for
    # navigation, but cannot by itself prove branch coverage.
    declared_branch_match = str(candidate.get("declared_branch_id") or "") == branch.id
    strong = declared_branch_match or bool(title_hits or summary_hits)
    score = 8.0 * len(title_hits) + 4.0 * len(summary_hits) + 1.0 * len(chunk_hits)
    if declared_branch_match:
        score += 20.0
    return {
        "eligible": strong,
        "score": round(score, 4),
        "declared_branch_match": declared_branch_match,
        "title_hits": title_hits,
        "summary_hits": summary_hits,
        "chunk_hits": chunk_hits,
    }


def _trusted_grounded_chunks(
    conn: sqlite3.Connection,
    *,
    lens_id: str,
) -> list[dict[str, Any]]:
    documents = conn.execute(
        """
        SELECT id, source_url, title, abstract_or_summary, raw_json
        FROM expert_corpus_documents
        WHERE lens_id=?
        ORDER BY updated_at DESC, id ASC
        """,
        (lens_id,),
    ).fetchall()
    source_docs = conn.execute(
        """
        SELECT id, normalized_event_id, source_url, title, source_type
        FROM source_documents
        ORDER BY updated_at DESC, id ASC
        """
    ).fetchall()
    source_by_url: dict[str, sqlite3.Row] = {}
    for row in source_docs:
        source_by_url.setdefault(_canonical_url(row["source_url"]), row)

    candidates: list[dict[str, Any]] = []
    for document in documents:
        raw = _loads(document["raw_json"])
        if (
            str(raw.get("identity_gate_status") or "") != "verified"
            or raw.get("method_evidence_eligible") is not True
        ):
            continue
        source_doc = source_by_url.get(_canonical_url(document["source_url"]))
        if source_doc is None:
            continue
        chunks = conn.execute(
            """
            SELECT id, text, char_count, chunk_index
            FROM document_chunks
            WHERE document_id=?
            ORDER BY chunk_index ASC, id ASC
            """,
            (source_doc["id"],),
        ).fetchall()
        for chunk in chunks:
            if int(chunk["char_count"] or 0) < 12:
                continue
            candidates.append(
                {
                    "chunk_id": str(chunk["id"]),
                    "document_id": str(source_doc["id"]),
                    "expert_corpus_document_id": str(document["id"]),
                    "normalized_event_id": str(source_doc["normalized_event_id"] or ""),
                    "source_url": str(source_doc["source_url"] or ""),
                    "source_type": str(source_doc["source_type"] or ""),
                    "title": str(document["title"] or source_doc["title"] or ""),
                    "summary": str(document["abstract_or_summary"] or ""),
                    "text": str(chunk["text"] or ""),
                    "char_count": int(chunk["char_count"] or 0),
                    "declared_branch_id": "",
                }
            )

    task_rows = conn.execute(
        """
        SELECT id, status, task_json
        FROM exploration_tasks
        WHERE task_type='agent_systems_branch_backfill' AND status='completed'
        """
    ).fetchall()
    branch_tasks: dict[str, dict[str, Any]] = {}
    for task_row in task_rows:
        task_payload = _loads(task_row["task_json"])
        branch_id = str(task_payload.get("ontology_branch_id") or "")
        source_urls = {
            _canonical_url(item.get("url"))
            for item in (task_payload.get("source_records") or [])
            if isinstance(item, dict) and item.get("url")
        }
        branch_tasks[str(task_row["id"])] = {
            "branch_id": branch_id,
            "source_urls": source_urls,
        }
    existing_keys = {(item["chunk_id"], item["declared_branch_id"]) for item in candidates}
    for source_doc in source_docs:
        source_raw = _loads(
            conn.execute(
                "SELECT raw_json FROM source_documents WHERE id=?",
                (source_doc["id"],),
            ).fetchone()[0]
        )
        provenance = (
            source_raw.get("provenance")
            if isinstance(source_raw.get("provenance"), dict)
            else {}
        )
        task_id = str(provenance.get("task_id") or "")
        task_info = branch_tasks.get(task_id)
        if not task_info or not task_info["branch_id"]:
            continue
        if _canonical_url(source_doc["source_url"]) not in task_info["source_urls"]:
            continue
        normalized_row = conn.execute(
            "SELECT normalized_json FROM normalized_events WHERE id=?",
            (source_doc["normalized_event_id"],),
        ).fetchone()
        normalized = _loads(normalized_row[0]) if normalized_row is not None else {}
        chunks = conn.execute(
            """
            SELECT id, text, char_count, chunk_index
            FROM document_chunks
            WHERE document_id=?
            ORDER BY chunk_index ASC, id ASC
            """,
            (source_doc["id"],),
        ).fetchall()
        for chunk in chunks:
            if int(chunk["char_count"] or 0) < 12:
                continue
            key = (str(chunk["id"]), str(task_info["branch_id"]))
            if key in existing_keys:
                continue
            candidates.append(
                {
                    "chunk_id": str(chunk["id"]),
                    "document_id": str(source_doc["id"]),
                    "expert_corpus_document_id": "",
                    "normalized_event_id": str(source_doc["normalized_event_id"] or ""),
                    "source_url": str(source_doc["source_url"] or ""),
                    "source_type": str(source_doc["source_type"] or ""),
                    "title": str(normalized.get("title") or source_doc["title"] or ""),
                    "summary": str(normalized.get("summary") or ""),
                    "text": str(chunk["text"] or ""),
                    "char_count": int(chunk["char_count"] or 0),
                    "declared_branch_id": str(task_info["branch_id"]),
                }
            )
            existing_keys.add(key)
    return candidates


def _queue_gap_task(
    conn: sqlite3.Connection,
    *,
    branch: AgentSystemsBranch,
    lens_id: str,
    now: str,
) -> str:
    topic_id = "topic_agent_systems"
    conn.execute(
        """
        INSERT INTO research_topics (id, title, status, priority, raw_json, created_at, updated_at)
        VALUES (?, 'Agent Systems', 'active', 'p0', ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET status='active', priority='p0', updated_at=excluded.updated_at
        """,
        (
            topic_id,
            json.dumps({"ontology": "agent_systems"}, sort_keys=True),
            now,
            now,
        ),
    )
    query = f"Agent Systems {branch.title} primary paper official code benchmark negative result"
    task_id = f"agent_systems_gap_{_digest(lens_id, branch.id, query)}"
    task_payload = {
        "generated_by": "agent_systems_branch_pack",
        "lens_id": lens_id,
        "ontology_branch_id": branch.id,
        "research_questions": list(branch.research_questions),
        "required_evidence_roles": list(branch.required_evidence_roles),
        "source_type_targets": list(branch.source_type_targets),
        "canonical_methods": list(branch.canonical_methods),
        "benchmark_families": list(branch.benchmark_families),
        "falsification_targets": list(branch.falsification_targets),
        "source_records": [
            {
                **dict(source),
                "ontology_branch_id": branch.id,
                "source_role": str(source.get("source_role") or "domain_primary_source"),
                "operator_evidence_roles": list(branch.required_evidence_roles),
                "operator_evidence_confidence": float(
                    source.get("operator_evidence_confidence") or 0.97
                ),
            }
            for source in branch.seed_sources
        ],
        "success_criteria": [
            "retrieve at least one identity-resolved primary or official document",
            "ground at least one readable full-text chunk",
            "include benchmark or negative evidence instead of a topic-only mention",
        ],
        "non_goals": [
            "Do not mark the branch covered from a generic survey related-work mention.",
            "Do not use unverified same-name author results.",
        ],
    }
    conn.execute(
        """
        INSERT INTO exploration_tasks
          (id, topic_id, parent_hypothesis_id, task_type, status, priority,
           privacy_scope, query, rationale, task_json, created_at, updated_at)
        VALUES (?, ?, NULL, 'agent_systems_branch_backfill', 'queued', 'p0',
                'public', ?, ?, ?, ?, ?)
        ON CONFLICT(topic_id, task_type, query) DO UPDATE SET
          status='queued',
          rationale=excluded.rationale,
          task_json=excluded.task_json,
          updated_at=excluded.updated_at
        """,
        (
            task_id,
            topic_id,
            query,
            f"Fill the evidence gap for Agent Systems branch {branch.title}.",
            json.dumps(task_payload, ensure_ascii=False, sort_keys=True),
            now,
            now,
        ),
    )
    return task_id


def build_agent_systems_branch_pack(
    conn: sqlite3.Connection,
    *,
    lens_id: str,
    ontology_path: str | Path,
    artifact_dir: str | Path,
    max_total_chunks: int = 64,
    max_chunks_per_branch: int = 8,
    queue_gap_tasks: bool = False,
) -> dict[str, Any]:
    """Allocate grounded evidence fairly across the eight Agent Systems branches."""

    conn.row_factory = sqlite3.Row
    ontology = load_agent_systems_ontology(ontology_path)
    candidates = _trusted_grounded_chunks(conn, lens_id=lens_id)
    ranked: dict[str, list[dict[str, Any]]] = {}
    for branch in ontology.branches:
        branch_candidates: list[dict[str, Any]] = []
        for candidate in candidates:
            score = _candidate_score(candidate, branch)
            if score["eligible"]:
                branch_candidates.append({**candidate, **score})
        branch_candidates.sort(
            key=lambda item: (
                float(item["score"]),
                len(item["title_hits"]),
                len(item["summary_hits"]),
                int(item["char_count"]),
                item["chunk_id"],
            ),
            reverse=True,
        )
        ranked[branch.id] = branch_candidates

    minimum_budget = sum(
        branch.minimum_chunks for branch in ontology.branches if ranked[branch.id]
    )
    effective_total_budget = max(int(max_total_chunks), minimum_budget)
    selected_by_branch: dict[str, list[dict[str, Any]]] = {
        branch.id: [] for branch in ontology.branches
    }
    globally_selected: set[str] = set()

    def reserve(
        branch_id: str,
        branch_ranked: list[dict[str, Any]],
        *,
        predicate: Any,
    ) -> bool:
        selected = selected_by_branch[branch_id]
        selected_chunk_ids = {item["chunk_id"] for item in selected}
        eligible = [
            item
            for item in branch_ranked
            if item["chunk_id"] not in selected_chunk_ids and predicate(item, selected)
        ]
        choice = next(
            (item for item in eligible if item["chunk_id"] not in globally_selected),
            eligible[0] if eligible else None,
        )
        if choice is None:
            return False
        selected.append(choice)
        globally_selected.add(choice["chunk_id"])
        return True

    # Evidence diversity is reserved before repeated chunks. Otherwise a long,
    # highly ranked paper can consume the whole branch budget and make a
    # one-document branch look complete even when independent evidence exists.
    for branch in ontology.branches:
        branch_ranked = ranked[branch.id]
        while len(
            {item["document_id"] for item in selected_by_branch[branch.id]}
        ) < branch.minimum_documents:
            selected_document_ids = {
                item["document_id"] for item in selected_by_branch[branch.id]
            }
            if not reserve(
                branch.id,
                branch_ranked,
                predicate=lambda item, _selected: (
                    item["document_id"] not in selected_document_ids
                ),
            ):
                break
        while len(selected_by_branch[branch.id]) < branch.minimum_chunks:
            if not reserve(
                branch.id,
                branch_ranked,
                predicate=lambda _item, _selected: True,
            ):
                break

    # Fill remaining per-branch quotas in rounds so one branch cannot starve
    # later branches merely because it has many matching chunks.
    while len(globally_selected) < effective_total_budget:
        progressed = False
        for branch in ontology.branches:
            selected = selected_by_branch[branch.id]
            branch_budget = max(branch.minimum_chunks, int(max_chunks_per_branch), 1)
            if len(selected) >= branch_budget:
                continue
            choice = next(
                (
                    item
                    for item in ranked[branch.id]
                    if item["chunk_id"] not in globally_selected
                ),
                None,
            )
            if choice is None:
                continue
            selected.append(choice)
            globally_selected.add(choice["chunk_id"])
            progressed = True
            if len(globally_selected) >= effective_total_budget:
                break
        if not progressed:
            break

    now = utc_now()
    gap_task_ids: list[str] = []
    coverage: list[dict[str, Any]] = []
    for branch in ontology.branches:
        selected = selected_by_branch[branch.id]
        document_ids = list(dict.fromkeys(item["document_id"] for item in selected))
        chunk_ids = [item["chunk_id"] for item in selected]
        source_urls = list(dict.fromkeys(item["source_url"] for item in selected))
        source_types = list(dict.fromkeys(item["source_type"] for item in selected))
        covered = (
            len(document_ids) >= branch.minimum_documents
            and len(chunk_ids) >= branch.minimum_chunks
        )
        if not covered and queue_gap_tasks:
            gap_task_ids.append(
                _queue_gap_task(conn, branch=branch, lens_id=lens_id, now=now)
            )
        coverage.append(
            {
                "branch_id": branch.id,
                "title": branch.title,
                "status": "covered" if covered else "gap",
                "document_ids": document_ids,
                "chunk_ids": chunk_ids,
                "source_urls": source_urls,
                "source_types": source_types,
                "coverage_requirements": {
                    "minimum_documents": branch.minimum_documents,
                    "minimum_chunks": branch.minimum_chunks,
                },
                "expert_corpus_document_ids": list(
                    dict.fromkeys(item["expert_corpus_document_id"] for item in selected)
                ),
                "evidence_ids": list(
                    dict.fromkeys(
                        item["normalized_event_id"]
                        for item in selected
                        if item["normalized_event_id"]
                    )
                ),
                "selected": [
                    {
                        "chunk_id": item["chunk_id"],
                        "document_id": item["document_id"],
                        "source_url": item["source_url"],
                        "title": item["title"],
                        "score": item["score"],
                        "title_hits": item["title_hits"],
                        "summary_hits": item["summary_hits"],
                        "chunk_hits": item["chunk_hits"],
                        "declared_branch_match": item["declared_branch_match"],
                    }
                    for item in selected
                ],
                "gap_queries": []
                if covered
                else [
                    f"{branch.title}: {question}"
                    for question in branch.research_questions
                ],
            }
        )
    conn.commit()

    covered_count = sum(item["status"] == "covered" for item in coverage)
    artifact_path = Path(artifact_dir) / "agent-systems-branch-pack.json"
    artifact_path.parent.mkdir(parents=True, exist_ok=True)
    result = {
        "schemaVersion": 1,
        "status": "pass" if covered_count == len(ontology.branches) else "partial",
        "lensId": lens_id,
        "ontologyDomain": ontology.domain_id,
        "requiredBranchCount": len(ontology.branches),
        "coveredBranchCount": covered_count,
        "gapBranchCount": len(ontology.branches) - covered_count,
        "candidateChunkCount": len(candidates),
        "selectedChunkIds": sorted(globally_selected),
        "requestedTotalChunkBudget": int(max_total_chunks),
        "effectiveTotalChunkBudget": effective_total_budget,
        "budgetExpandedForMinimums": effective_total_budget > int(max_total_chunks),
        "queuedGapTaskCount": len(gap_task_ids),
        "queuedGapTaskIds": gap_task_ids,
        "branchCoverage": coverage,
        "artifactPath": str(artifact_path),
        "createdAt": now,
    }
    write_json(artifact_path, result)
    return result


def project_agent_systems_branch_pack_to_topic(
    conn: sqlite3.Connection,
    *,
    topic_id: str,
    run_id: str,
    branch_pack: dict[str, Any],
) -> dict[str, Any]:
    """Project validated branch-pack selections into canonical topic evidence.

    The branch pack is a retrieval artifact, not canonical research state. This
    projection verifies every selected document/chunk pair before materializing
    one idempotent topic-evidence row per selected document.
    """

    conn.row_factory = sqlite3.Row
    if conn.execute("SELECT 1 FROM research_topics WHERE id=?", (topic_id,)).fetchone() is None:
        raise KeyError(f"research topic not found: {topic_id}")
    if int(branch_pack.get("schemaVersion") or 0) != 1:
        raise ValueError("unsupported Agent Systems branch-pack schema")
    if str(branch_pack.get("ontologyDomain") or "") != "agent_systems":
        raise ValueError("branch pack is not bound to the Agent Systems ontology")
    coverage = branch_pack.get("branchCoverage")
    if not isinstance(coverage, list) or not coverage:
        raise ValueError("Agent Systems branch pack has no branch coverage")

    by_document: dict[str, dict[str, Any]] = {}
    selected_chunk_ids: set[str] = set()
    for branch in coverage:
        if not isinstance(branch, dict):
            raise ValueError("Agent Systems branch coverage entries must be objects")
        branch_id = str(branch.get("branch_id") or "").strip()
        if not branch_id:
            raise ValueError("Agent Systems branch coverage is missing branch_id")
        expert_document_ids = [
            str(value)
            for value in branch.get("expert_corpus_document_ids") or []
            if str(value).strip()
        ]
        for selected in branch.get("selected") or []:
            if not isinstance(selected, dict):
                raise ValueError("Agent Systems branch selection must be an object")
            document_id = str(selected.get("document_id") or "").strip()
            chunk_id = str(selected.get("chunk_id") or "").strip()
            if not document_id or not chunk_id:
                raise ValueError("Agent Systems branch selection is missing document or chunk")
            row = conn.execute(
                """
                SELECT sd.id AS document_id, sd.normalized_event_id, sd.source_url,
                       sd.title, sd.privacy_scope, dc.id AS chunk_id
                FROM source_documents sd
                JOIN document_chunks dc ON dc.document_id=sd.id
                WHERE sd.id=? AND dc.id=?
                """,
                (document_id, chunk_id),
            ).fetchone()
            if row is None:
                document_exists = conn.execute(
                    "SELECT 1 FROM source_documents WHERE id=?", (document_id,)
                ).fetchone()
                chunk_exists = conn.execute(
                    "SELECT document_id FROM document_chunks WHERE id=?", (chunk_id,)
                ).fetchone()
                if document_exists is not None and chunk_exists is not None:
                    raise ValueError(
                        "selected chunk does not belong to selected document: "
                        f"{chunk_id} -> {document_id}"
                    )
                raise ValueError(
                    f"selected Agent Systems evidence is missing: {document_id}/{chunk_id}"
                )
            declared_url = _canonical_url(selected.get("source_url"))
            stored_url = _canonical_url(row["source_url"])
            if declared_url and declared_url != stored_url:
                raise ValueError(
                    f"selected source URL changed for Agent Systems document {document_id}"
                )
            item = by_document.setdefault(
                document_id,
                {
                    "row": dict(row),
                    "branch_ids": set(),
                    "chunk_ids": set(),
                    "expert_corpus_document_ids": set(),
                },
            )
            item["branch_ids"].add(branch_id)
            item["chunk_ids"].add(chunk_id)
            item["expert_corpus_document_ids"].update(expert_document_ids)
            selected_chunk_ids.add(chunk_id)

    branch_pack_sha256 = hashlib.sha256(
        _canonical_json(branch_pack).encode("utf-8")
    ).hexdigest()
    now = utc_now()
    inserted = 0
    for document_id, item in sorted(by_document.items()):
        row = item["row"]
        evidence_id = f"topic_evidence_{_digest(topic_id, document_id, size=24)}"
        existed = conn.execute(
            "SELECT 1 FROM topic_evidence WHERE id=?", (evidence_id,)
        ).fetchone() is not None
        raw = {
            "projection": "agent_systems_branch_pack",
            "run_id": run_id,
            "branch_pack_sha256": branch_pack_sha256,
            "branch_pack_status": str(branch_pack.get("status") or ""),
            "document_id": document_id,
            "branch_ids": sorted(item["branch_ids"]),
            "selected_chunk_ids": sorted(item["chunk_ids"]),
            "expert_corpus_document_ids": sorted(item["expert_corpus_document_ids"]),
        }
        conn.execute(
            """
            INSERT INTO topic_evidence
              (id, topic_id, evidence_type, ref_id, source_id, evidence_url,
               strength, layer, privacy_level, observed_at, raw_json)
            VALUES (?, ?, 'agent_systems_branch_document', ?, NULL, ?, 95,
                    'fact', ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
              ref_id=excluded.ref_id,
              evidence_url=excluded.evidence_url,
              strength=excluded.strength,
              layer=excluded.layer,
              privacy_level=excluded.privacy_level,
              raw_json=excluded.raw_json
            """,
            (
                evidence_id,
                topic_id,
                str(row.get("normalized_event_id") or document_id),
                str(row.get("source_url") or ""),
                str(row.get("privacy_scope") or "public"),
                now,
                _canonical_json(raw),
            ),
        )
        if not existed:
            inserted += 1
    conn.commit()
    return {
        "status": "pass",
        "topic_id": topic_id,
        "run_id": run_id,
        "branch_pack_sha256": branch_pack_sha256,
        "branch_count": len(coverage),
        "selected_document_count": len(by_document),
        "selected_chunk_count": len(selected_chunk_ids),
        "projected_document_count": inserted,
    }
