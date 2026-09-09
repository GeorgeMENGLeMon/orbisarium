from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path

from getinfo.intelligence.document_grounding import ensure_source_documents
from getinfo.intelligence.daily_heavy import run_daily_heavy_analysis
from getinfo.intelligence import exploration_loop, exploration_scheduler
from getinfo.intelligence.exploration_loop import run_exploration_loop
from getinfo.intelligence.exploration_scheduler import (
    schedule_exploration_backlog,
    task_execution_rank,
)
from getinfo.reporting.family import build_report_family
from getinfo.storage.sqlite_capsule import init_sqlite
from getinfo.utils import utc_now


def _conn(tmp_path: Path) -> sqlite3.Connection:
    db = tmp_path / "scheduler.sqlite"
    init_sqlite(db)
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        INSERT INTO research_topics (id, title, status, priority, raw_json, created_at, updated_at)
        VALUES ('topic_scheduler', 'Scheduler Topic', 'active', 'p0', '{}', ?, ?)
        """,
        (utc_now(), utc_now()),
    )
    return conn


def _insert_task(
    conn: sqlite3.Connection,
    *,
    task_id: str,
    task_type: str,
    priority: str,
    topic_id: str = "topic_scheduler",
    privacy_scope: str = "public",
    query: str | None = None,
    task_json: dict[str, object] | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO exploration_tasks
          (id, topic_id, parent_hypothesis_id, task_type, status, priority, privacy_scope,
           query, rationale, task_json, created_at, updated_at)
        VALUES (?, ?, NULL, ?, 'candidate', ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            task_id,
            topic_id,
            task_type,
            priority,
            privacy_scope,
            query or f"{task_type} query",
            f"Rationale for {task_type}",
            json.dumps(task_json or {"task_id": task_id}, ensure_ascii=False),
            utc_now(),
            utc_now(),
        ),
    )
    conn.commit()


def _verified_raw(query: str, **extra: object) -> dict[str, object]:
    """Mark only explicit success fixtures as independently verified evidence."""

    return {
        "query": query,
        "identity_verification": {
            "authority": "operator_verified",
            "verified": True,
            "source_family_verified": True,
        },
        **extra,
    }


def test_bing_rss_provider_parses_no_key_web_results(monkeypatch) -> None:
    import xml.etree.ElementTree as ET

    payload = ET.fromstring(
        """
        <rss version="2.0"><channel>
          <item>
            <title>Kernel Design Agents</title>
            <link>https://github.com/mit-han-lab/kernel-design-agents</link>
            <description>Official implementation and benchmark workflow.</description>
            <pubDate>Mon, 20 Jul 2026 00:00:00 GMT</pubDate>
          </item>
        </channel></rss>
        """
    )
    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.fetch_xml",
        lambda *_args, **_kwargs: payload,
    )

    results = exploration_loop._bing_rss_search("Kernel Design Agents", max_results=3)

    assert results == [
        {
            "provider": "bing_rss",
            "title": "Kernel Design Agents",
            "url": "https://github.com/mit-han-lab/kernel-design-agents",
            "summary": "Official implementation and benchmark workflow.",
            "source_type": "web_search",
            "raw": {
                "query": "Kernel Design Agents",
                "discovery_only": True,
                "published_at": "Mon, 20 Jul 2026 00:00:00 GMT",
            },
            "published_at": "Mon, 20 Jul 2026 00:00:00 GMT",
            "score_hint": 0.58,
        }
    ]


def test_dossier_topic_chunks_are_loaded_as_relevant_initial_evidence(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        conn.execute(
            """
            INSERT INTO sources (id, name, type, platform, status, tier, collector, raw_json)
            VALUES
              ('src_kda', 'KDA', 'github_discussions', 'github', 'active', 1, 'fixture', '{}'),
              ('src_flashinfer', 'FlashInfer', 'official_docs', 'web', 'active', 1, 'fixture', '{}'),
              ('src_other', 'Other', 'official_docs', 'web', 'active', 1, 'fixture', '{}')
            """
        )
        conn.execute(
            """
            INSERT INTO research_topics (id, title, status, priority, raw_json, created_at, updated_at)
            VALUES ('topic_focus', 'Kernel Design AutoResearch', 'active', 'p0', '{}', ?, ?),
                   ('topic_other', 'Other Topic', 'active', 'p1', '{}', ?, ?)
            """,
            (utc_now(), utc_now(), utc_now(), utc_now()),
        )
        for suffix, source_id, topic_id, title, text in (
            (
                "kda",
                "src_kda",
                "topic_focus",
                "Kernel Design Agents implementation",
                "Coder verifier loop, task contract, baseline and benchmark evidence.",
            ),
            (
                "flashinfer",
                "src_flashinfer",
                "topic_focus",
                "FlashInfer benchmark rules",
                "Official workload, baseline latency, candidate latency and evaluation rules.",
            ),
            (
                "other",
                "src_other",
                "topic_other",
                "Unrelated robotics article",
                "Robot manipulation and spatial planning.",
            ),
        ):
            normalized_id = f"norm_{suffix}"
            document_id = f"doc_{suffix}"
            conn.execute(
                """
                INSERT INTO topic_evidence
                  (id, topic_id, evidence_type, ref_id, source_id, evidence_url,
                   strength, layer, privacy_level, observed_at, raw_json)
                VALUES (?, ?, 'normalized_event', ?, ?, ?, 90, 'fact', 'public', ?, '{}')
                """,
                (
                    f"topic_ev_{suffix}",
                    topic_id,
                    normalized_id,
                    source_id,
                    f"https://example.test/{suffix}",
                    utc_now(),
                ),
            )
            conn.execute(
                """
                INSERT INTO source_documents
                  (id, normalized_event_id, source_url, title, source_type, privacy_scope,
                   license_status, extraction_method, raw_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, 'fixture', 'public', 'public', 'fixture', '{}', ?, ?)
                """,
                (
                    document_id,
                    normalized_id,
                    f"https://example.test/{suffix}",
                    title,
                    utc_now(),
                    utc_now(),
                ),
            )
            conn.execute(
                """
                INSERT INTO document_chunks
                  (id, document_id, chunk_index, block_ids_json, text, char_count,
                   content_hash, raw_json, created_at)
                VALUES (?, ?, 0, '[]', ?, ?, ?, '{}', ?)
                """,
                (
                    f"chunk_{suffix}",
                    document_id,
                    text,
                    len(text),
                    f"hash_{suffix}",
                    utc_now(),
                ),
            )
        conn.commit()

        results = exploration_loop._load_source_document_results(
            conn,
            topic_id="topic_focus",
            query="Kernel Design Agents FlashInfer baseline benchmark",
            limit=6,
        )

    assert {result["url"] for result in results} == {
        "https://example.test/kda",
        "https://example.test/flashinfer",
    }
    assert all(result["provider"] == "dossier_topic_chunks" for result in results)
    assert all(result["raw"]["identity_verification"]["verified"] for result in results)
    assert all(
        exploration_loop._legacy_result_identity(
            result,
            privacy_scope="public",
        ).independence_verified
        for result in results
    )
    assert len(
        {
            result["raw"]["identity_verification"]["independence_group"]
            for result in results
        }
    ) == 2


def test_successful_capture_receipt_verifies_document_without_promoting_source(
    tmp_path: Path,
) -> None:
    now = utc_now()
    with _conn(tmp_path) as conn:
        conn.execute(
            """
            INSERT INTO sources (id, name, type, platform, status, tier, collector, raw_json)
            VALUES ('src_candidate_repo', 'Candidate Repo', 'github_discussions',
                    'github', 'candidate', 1, 'source_coverage', '{}')
            """
        )
        conn.execute(
            """
            INSERT INTO source_universe_sources
              (id, identity_key, display_name, source_type, canonical_url,
               lifecycle_status, trust_ceiling, parent_entity_id, privacy_scope,
               quality_json, admission_json, refresh_policy_json, created_at,
               updated_at, raw_json)
            VALUES ('src_candidate_repo', 'github:mit-han-lab/kernel-design-agents',
                    'Candidate Repo', 'github_discussions',
                    'https://github.com/mit-han-lab/kernel-design-agents',
                    'candidate', 'unverified', NULL, 'public', '{}',
                    '{"identity":{"verified":false,"independent_evidence_count":0}}',
                    '{}', ?, ?, '{}')
            """,
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO source_capture_receipts_v2
              (id, source_id, success, captured_at, method, content_sha256,
               body_bytes, status_code, error_type, privacy_scope, raw_json)
            VALUES ('capture_candidate_repo', 'src_candidate_repo', 1, ?,
                    'github_repository_snapshot_api', ?, 2048, 200, NULL,
                    'public', '{"run_id":"capture_run"}')
            """,
            (now, "a" * 64),
        )
        conn.execute(
            """
            INSERT INTO research_topics (id, title, status, priority, raw_json, created_at, updated_at)
            VALUES ('topic_capture_receipt', 'Capture receipt', 'active', 'p0', '{}', ?, ?)
            """,
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO topic_evidence
              (id, topic_id, evidence_type, ref_id, source_id, evidence_url,
               strength, layer, privacy_level, observed_at, raw_json)
            VALUES ('topic_ev_candidate_repo', 'topic_capture_receipt', 'normalized_event',
                    'norm_candidate_repo', 'src_candidate_repo',
                    'https://github.com/mit-han-lab/kernel-design-agents',
                    90, 'fact', 'public', ?, '{}')
            """,
            (now,),
        )
        conn.execute(
            """
            INSERT INTO source_documents
              (id, normalized_event_id, source_url, title, source_type, privacy_scope,
               license_status, extraction_method, raw_json, created_at, updated_at)
            VALUES ('doc_candidate_repo', 'norm_candidate_repo',
                    'https://github.com/mit-han-lab/kernel-design-agents',
                    'Kernel Design Agents', 'github_discussions', 'public', 'public',
                    'github_repository_snapshot_api', '{}', ?, ?)
            """,
            (now, now),
        )
        text = "Kernel Design Agents defines a coder-verifier workflow and benchmark contract."
        conn.execute(
            """
            INSERT INTO document_chunks
              (id, document_id, chunk_index, block_ids_json, text, char_count,
               content_hash, raw_json, created_at)
            VALUES ('chunk_candidate_repo', 'doc_candidate_repo', 0, '[]', ?, ?, ?, '{}', ?)
            """,
            (text, len(text), "b" * 64, now),
        )
        conn.commit()

        results = exploration_loop._load_source_document_results(
            conn,
            topic_id="topic_capture_receipt",
            query="Kernel Design Agents coder verifier benchmark",
            limit=2,
            run_id="capture_run",
        )
        stale_results = exploration_loop._load_source_document_results(
            conn,
            topic_id="topic_capture_receipt",
            query="Kernel Design Agents coder verifier benchmark",
            limit=2,
            run_id="different_run",
        )
        source_status = conn.execute(
            "SELECT status FROM sources WHERE id='src_candidate_repo'"
        ).fetchone()[0]

    assert len(results) == 1
    identity = results[0]["raw"]["identity_verification"]
    assert identity["verified"] is True
    assert identity["authority"] == "direct_capture_receipt"
    assert identity["capture_receipt_id"] == "capture_candidate_repo"
    canonical_identity = exploration_loop._legacy_result_identity(
        results[0],
        privacy_scope="public",
    )
    assert canonical_identity.independence_verified is True
    assert canonical_identity.source_family_verified is True
    stale_identity = stale_results[0]["raw"]["identity_verification"]
    assert stale_identity["verified"] is False
    assert stale_identity["authority"] == "stored_source_document"
    assert source_status == "candidate"


def _install_successful_exploration_ai(
    monkeypatch,
    *,
    next_tasks: list[dict[str, object]] | None = None,
    preserve_critic_gaps: bool = False,
) -> None:
    def fake_ai_agent(**kwargs):
        if kwargs["agent_id"] == "exploration_critic":
            fallback = dict(kwargs.get("fallback") or {})
            return {
                **(fallback if preserve_critic_gaps else {}),
                "gaps": list(fallback.get("gaps", ())) if preserve_critic_gaps else [],
                "follow_up_queries": list(fallback.get("follow_up_queries", ())) if preserve_critic_gaps else [],
                "converged": True,
                "reason": "Fixture critic completed through the governed adapter.",
                "risk_flags": [],
                "_ai": {"status": "pass", "provider": "fixture", "model": "fixture-high"},
            }
        evidence = kwargs.get("evidence_pack", {}).get("evidence", [])
        evidence_urls = [
            str(item.get("url"))
            for item in evidence
            if isinstance(item, dict) and str(item.get("url") or "").startswith("http")
        ]
        return {
            "title": "Grounded exploration synthesis",
            "summary": "The fixture synthesis is grounded to the captured provider evidence.",
            "hypotheses": [
                {
                    "title": "The captured evidence supports a bounded next experiment.",
                    "layer": "inference",
                    "evidence_urls": evidence_urls[:3],
                    "confidence": 0.7,
                }
            ],
            "contradictions": [],
            "next_exploration_tasks": list(next_tasks or []),
            "_ai": {"status": "pass", "provider": "fixture", "model": "fixture-high"},
        }

    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.run_ai_json_agent", fake_ai_agent
    )


def test_schedule_exploration_backlog_queues_public_tasks_within_budget(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        _insert_task(conn, task_id="task_paper", task_type="paper_lineage_search", priority="p0")
        _insert_task(conn, task_id="task_github", task_type="github_implementation_search", priority="p1")
        _insert_task(conn, task_id="task_lab", task_type="lab_strategy_backfill", priority="p1")
        _insert_task(
            conn,
            task_id="task_private",
            task_type="private_browser_followup",
            priority="p0",
            privacy_scope="private_personalized",
        )

        result = schedule_exploration_backlog(
            conn,
            run_id="schedule_test",
            artifact_dir=tmp_path,
            budget_points=3,
            limit=10,
            execute_private=False,
        )
        statuses = {
            row["id"]: row["status"]
            for row in conn.execute("SELECT id, status FROM exploration_tasks ORDER BY id").fetchall()
        }
        artifact = tmp_path / "exploration-backlog-schedule.json"

    assert result["queued_count"] == 2
    assert result["budget_used"] == 3
    assert result["private_deferred_count"] == 1
    assert statuses["task_paper"] == "queued"
    assert statuses["task_github"] == "queued"
    assert statuses["task_lab"] == "candidate"
    assert statuses["task_private"] == "candidate"
    assert artifact.exists()
    payload = json.loads(artifact.read_text(encoding="utf-8"))
    assert payload["budget"]["used"] == 3
    assert {item["task_id"] for item in payload["queued"]} == {"task_paper", "task_github"}


def test_scheduler_queue_cas_cannot_requeue_running_task(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        _insert_task(
            conn,
            task_id="task_claimed_during_schedule",
            task_type="cross_source_validation",
            priority="p0",
        )
        conn.execute(
            "UPDATE exploration_tasks SET status='running' WHERE id=?",
            ("task_claimed_during_schedule",),
        )
        conn.commit()

        queued = exploration_scheduler._queue_task_if_schedulable(
            conn,
            task_id="task_claimed_during_schedule",
            updated_at=utc_now(),
        )
        status = conn.execute(
            "SELECT status FROM exploration_tasks WHERE id=?",
            ("task_claimed_during_schedule",),
        ).fetchone()[0]

    assert queued is False
    assert status == "running"


def test_two_connections_claim_one_task_and_only_winner_calls_provider(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "concurrent-claim.sqlite"
    init_sqlite(db_path)
    with sqlite3.connect(db_path) as seed:
        seed.row_factory = sqlite3.Row
        seed.execute(
            """
            INSERT INTO research_topics
              (id, title, status, priority, raw_json, created_at, updated_at)
            VALUES ('topic_claim', 'Claim Topic', 'active', 'p0', '{}', ?, ?)
            """,
            (utc_now(), utc_now()),
        )
        _insert_task(
            seed,
            task_id="task_claim_once",
            task_type="cross_source_validation",
            priority="p0",
            topic_id="topic_claim",
            query="Claim this task once.",
            task_json={
                "generated_by": "expert_lens_depth_improvement",
                "origin_run_id": "closure_run_claim",
                "parent_run_id": "parent_claim",
                "source_iteration_id": "iteration_claim",
                "source_depth_task_id": "depth_loop_loop_closure",
                "dossier_id": "dossier_claim",
                "dossier_snapshot_sha256": "a" * 64,
            },
        )
        seed.execute(
            "UPDATE exploration_tasks SET status='queued' WHERE id='task_claim_once'"
        )
        seed.commit()

    barrier = threading.Barrier(2)
    result_lock = threading.Lock()
    results: list[dict[str, object]] = []
    provider_claim_ids: list[str] = []

    def worker(claim_id: str) -> None:
        with sqlite3.connect(db_path, timeout=10) as conn:
            conn.row_factory = sqlite3.Row
            task = dict(
                conn.execute(
                    "SELECT * FROM exploration_tasks WHERE id='task_claim_once'"
                ).fetchone()
            )
            barrier.wait()
            result = exploration_loop._claim_exploration_task(
                conn,
                run_id="closure_run_claim",
                task=task,
                source_mode="multi_round_provider_router",
                initial_run_payload={"query": task["query"]},
                lease_seconds=120,
                claim_id=claim_id,
                now="2026-08-25T12:00:00+00:00",
            )
            with result_lock:
                results.append(result)
                if result["status"] in {"acquired", "reclaimed"}:
                    provider_claim_ids.append(claim_id)

    first = threading.Thread(target=worker, args=("claim_first",))
    second = threading.Thread(target=worker, args=("claim_second",))
    first.start()
    second.start()
    first.join(timeout=15)
    second.join(timeout=15)

    assert not first.is_alive()
    assert not second.is_alive()
    assert sorted(str(item["status"]) for item in results) == ["acquired", "active"]
    assert len(provider_claim_ids) == 1
    with sqlite3.connect(db_path) as conn:
        task_status = conn.execute(
            "SELECT status FROM exploration_tasks WHERE id='task_claim_once'"
        ).fetchone()[0]
        run_rows = conn.execute(
            "SELECT status, raw_json FROM exploration_runs WHERE task_id='task_claim_once'"
        ).fetchall()
    assert task_status == "running"
    assert len(run_rows) == 1
    assert run_rows[0][0] == "running"
    assert json.loads(run_rows[0][1])["execution_claim"]["claim_id"] in provider_claim_ids


def test_expired_same_run_claim_is_reclaimed_and_old_finalization_is_fenced(
    tmp_path: Path,
) -> None:
    with _conn(tmp_path) as conn:
        _insert_task(
            conn,
            task_id="task_expired_claim",
            task_type="cross_source_validation",
            priority="p0",
            query="Reclaim only the expired matching task.",
            task_json={
                "generated_by": "expert_lens_depth_improvement",
                "origin_run_id": "closure_run_expired",
                "parent_run_id": "parent_expired",
                "source_iteration_id": "iteration_expired",
                "source_depth_task_id": "depth_loop_loop_closure",
                "dossier_id": "dossier_expired",
                "dossier_snapshot_sha256": "b" * 64,
            },
        )
        conn.execute(
            "UPDATE exploration_tasks SET status='queued' WHERE id='task_expired_claim'"
        )
        conn.commit()
        task = dict(
            conn.execute(
                "SELECT * FROM exploration_tasks WHERE id='task_expired_claim'"
            ).fetchone()
        )
        first = exploration_loop._claim_exploration_task(
            conn,
            run_id="closure_run_expired",
            task=task,
            source_mode="multi_round_provider_router",
            initial_run_payload={"query": task["query"]},
            lease_seconds=30,
            claim_id="claim_old",
            now="2026-08-25T12:00:00+00:00",
        )
        reclaimed = exploration_loop._claim_exploration_task(
            conn,
            run_id="closure_run_expired",
            task=task,
            source_mode="multi_round_provider_router",
            initial_run_payload={"query": task["query"]},
            lease_seconds=60,
            claim_id="claim_new",
            now="2026-08-25T12:01:00+00:00",
        )
        old_finished = exploration_loop._finalize_exploration_claim(
            conn,
            run_id="closure_run_expired",
            task_id="task_expired_claim",
            claim_id="claim_old",
            run_status="completed",
            task_status="completed",
            result_raw_event_id=None,
            result_normalized_event_id=None,
            final_run_payload={"outcome": "old"},
            finished_at="2026-08-25T12:01:01+00:00",
        )
        active_claim = json.loads(
            conn.execute(
                "SELECT raw_json FROM exploration_runs WHERE task_id='task_expired_claim'"
            ).fetchone()[0]
        )["execution_claim"]["claim_id"]
        new_finished = exploration_loop._finalize_exploration_claim(
            conn,
            run_id="closure_run_expired",
            task_id="task_expired_claim",
            claim_id="claim_new",
            run_status="completed",
            task_status="completed",
            result_raw_event_id=None,
            result_normalized_event_id=None,
            final_run_payload={"outcome": "new"},
            finished_at="2026-08-25T12:01:02+00:00",
        )
        final_status = conn.execute(
            "SELECT status FROM exploration_tasks WHERE id='task_expired_claim'"
        ).fetchone()[0]

    assert first["status"] == "acquired"
    assert reclaimed["status"] == "reclaimed"
    assert old_finished is False
    assert active_claim == "claim_new"
    assert new_finished is True
    assert final_status == "completed"


def test_expired_claim_rejects_other_run_and_changed_immutable_binding(
    tmp_path: Path,
) -> None:
    with _conn(tmp_path) as conn:
        _insert_task(
            conn,
            task_id="task_bound_claim",
            task_type="cross_source_validation",
            priority="p0",
            query="Keep the claim bound.",
            task_json={
                "generated_by": "expert_lens_depth_improvement",
                "origin_run_id": "closure_run_bound",
                "parent_run_id": "parent_bound",
                "source_iteration_id": "iteration_bound",
                "source_depth_task_id": "depth_loop_loop_closure",
                "dossier_id": "dossier_bound",
                "dossier_snapshot_sha256": "c" * 64,
            },
        )
        conn.execute(
            "UPDATE exploration_tasks SET status='queued' WHERE id='task_bound_claim'"
        )
        conn.commit()
        task = dict(
            conn.execute(
                "SELECT * FROM exploration_tasks WHERE id='task_bound_claim'"
            ).fetchone()
        )
        exploration_loop._claim_exploration_task(
            conn,
            run_id="closure_run_bound",
            task=task,
            source_mode="multi_round_provider_router",
            initial_run_payload={"query": task["query"]},
            lease_seconds=1,
            claim_id="claim_bound",
            now="2026-08-25T12:00:00+00:00",
        )
        other_run = exploration_loop._claim_exploration_task(
            conn,
            run_id="other_run",
            task=task,
            source_mode="multi_round_provider_router",
            initial_run_payload={"query": task["query"]},
            lease_seconds=60,
            claim_id="claim_other_run",
            now="2026-08-25T12:01:00+00:00",
        )
        payload = json.loads(task["task_json"])
        payload["dossier_snapshot_sha256"] = "d" * 64
        conn.execute(
            "UPDATE exploration_tasks SET task_json=? WHERE id='task_bound_claim'",
            (json.dumps(payload, sort_keys=True),),
        )
        conn.commit()
        changed_task = dict(
            conn.execute(
                "SELECT * FROM exploration_tasks WHERE id='task_bound_claim'"
            ).fetchone()
        )
        changed_binding = exploration_loop._claim_exploration_task(
            conn,
            run_id="closure_run_bound",
            task=changed_task,
            source_mode="multi_round_provider_router",
            initial_run_payload={"query": changed_task["query"]},
            lease_seconds=60,
            claim_id="claim_changed_binding",
            now="2026-08-25T12:01:00+00:00",
        )

    assert other_run["status"] == "owned_by_other_run"
    assert changed_binding["status"] == "binding_mismatch"


def test_legacy_running_task_without_valid_claim_fails_closed_before_provider(
    tmp_path: Path, monkeypatch
) -> None:
    provider_calls = 0

    def provider(*_args, **_kwargs):
        nonlocal provider_calls
        provider_calls += 1
        return []

    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.PROVIDERS",
        {name: provider for name in ("brave_web", "hn_algolia", "github_repos", "arxiv_api", "openalex")},
    )
    with _conn(tmp_path) as conn:
        _insert_task(
            conn,
            task_id="task_legacy_running",
            task_type="cross_source_validation",
            priority="p0",
            query="Do not execute an unclaimed legacy task.",
            task_json={"origin_run_id": "legacy_run"},
        )
        conn.execute(
            "UPDATE exploration_tasks SET status='running' WHERE id='task_legacy_running'"
        )
        conn.commit()

        result = run_exploration_loop(
            conn,
            run_id="legacy_run",
            artifact_dir=tmp_path,
            require_queued=True,
            origin_run_id="legacy_run",
            max_rounds=1,
        )

    assert result["blocked"] == 1
    assert result["invalid_claim_count"] == 1
    assert provider_calls == 0


def test_scheduler_prioritizes_direct_evidence_tasks_before_broad_backfill(
    tmp_path: Path,
) -> None:
    with _conn(tmp_path) as conn:
        _insert_task(
            conn,
            task_id="task_broad_author",
            task_type="author_knowledge_backfill",
            priority="p1",
            query="Kernel Design Agents author background related work",
        )
        _insert_task(
            conn,
            task_id="task_exact_repo",
            task_type="source_repository_reread",
            priority="p1",
            query="site:github.com/mit-han-lab/mlsys2026-flashinfer-contest benchmark",
        )

        result = schedule_exploration_backlog(
            conn,
            run_id="direct-first-schedule",
            artifact_dir=tmp_path,
            budget_points=10,
            limit=1,
        )

    assert [item["task_id"] for item in result["queued"]] == ["task_exact_repo"]


def test_source_document_reread_is_a_direct_evidence_task() -> None:
    assert task_execution_rank(
        "source_document_reread",
        "site:bench.flashinfer.ai/docs/llms.txt FlashInfer evaluation schema",
    ) == 0


def test_exact_document_reread_precedes_expensive_reproduction_probe() -> None:
    query = "site:github.com/mit-han-lab/mlsys2026-flashinfer-contest benchmark"
    assert task_execution_rank("source_document_reread", query) < task_execution_rank(
        "reproduction_probe",
        query,
    )


def test_executor_prioritizes_direct_evidence_tasks_before_broad_backfill(
    tmp_path: Path,
) -> None:
    with _conn(tmp_path) as conn:
        _insert_task(
            conn,
            task_id="task_broad_context",
            task_type="contextual_backfill",
            priority="p1",
            query="Kernel Design Agents broad context",
        )
        _insert_task(
            conn,
            task_id="task_exact_results",
            task_type="official_results_search",
            priority="p1",
            query="site:github.com/mit-han-lab/mlsys2026-flashinfer-contest official results",
        )

        result = run_exploration_loop(
            conn,
            run_id="direct-first-executor",
            artifact_dir=tmp_path,
            limit=1,
            dry_run=True,
        )

    assert [item["task_id"] for item in result["planned"]] == ["task_exact_results"]


def test_scheduler_and_executor_can_scope_work_to_one_dossier_topic(
    tmp_path: Path, monkeypatch
) -> None:
    with _conn(tmp_path) as conn:
        conn.execute(
            """
            INSERT INTO research_topics (id, title, status, priority, raw_json, created_at, updated_at)
            VALUES ('topic_other', 'Other Topic', 'active', 'p0', '{}', ?, ?)
            """,
            (utc_now(), utc_now()),
        )
        _insert_task(
            conn,
            task_id="task_golden",
            task_type="paper_lineage_search",
            priority="p0",
            query="golden dossier query",
            task_json={"origin_run_id": "topic_scoped_run"},
        )
        _insert_task(
            conn,
            task_id="task_stale_same_topic",
            task_type="paper_lineage_search",
            priority="p0",
            query="stale same-topic query",
            task_json={"origin_run_id": "older_run"},
        )
        _insert_task(
            conn,
            task_id="task_other",
            task_type="paper_lineage_search",
            priority="p0",
            topic_id="topic_other",
            query="unrelated universe query",
        )

        scheduled = schedule_exploration_backlog(
            conn,
            run_id="topic_scoped_schedule",
            artifact_dir=tmp_path,
            budget_points=4,
            limit=10,
            topic_ids=("topic_scheduler",),
            origin_run_id="topic_scoped_run",
        )

        def fake_provider(query: str, *, max_results: int = 5) -> list[dict[str, object]]:
            return [
                {
                    "provider": "fixture_provider",
                    "title": f"Evidence for {query}",
                    "url": f"https://example.com/{query.replace(' ', '-')}",
                    "summary": "Topic-scoped evidence.",
                    "source_type": "paper_index",
                    "raw": _verified_raw(query),
                    "published_at": "2026-07-21",
                    "score_hint": 0.9,
                }
            ]

        monkeypatch.setattr(
            "getinfo.intelligence.exploration_loop.PROVIDERS",
            {name: fake_provider for name in ("brave_web", "hn_algolia", "github_repos", "arxiv_api", "openalex")},
        )
        _install_successful_exploration_ai(monkeypatch)
        executed = run_exploration_loop(
            conn,
            run_id="topic_scoped_execute",
            artifact_dir=tmp_path,
            limit=10,
            max_rounds=1,
            max_results_per_provider=1,
            require_queued=True,
            topic_ids=("topic_scheduler",),
            origin_run_id="topic_scoped_run",
        )
        statuses = {
            row["id"]: row["status"]
            for row in conn.execute("SELECT id, status FROM exploration_tasks ORDER BY id")
        }

    assert scheduled["queued_count"] == 1
    assert scheduled["topic_ids"] == ["topic_scheduler"]
    assert scheduled["origin_run_id"] == "topic_scoped_run"
    assert executed["inspected"] == 1
    assert executed["topic_ids"] == ["topic_scheduler"]
    assert statuses == {
        "task_golden": "completed",
        "task_other": "candidate",
        "task_stale_same_topic": "candidate",
    }


def test_run_exploration_loop_can_require_scheduler_queued_tasks(tmp_path: Path, monkeypatch) -> None:
    with _conn(tmp_path) as conn:
        _insert_task(conn, task_id="task_queued", task_type="paper_lineage_search", priority="p0", query="queued")
        _insert_task(conn, task_id="task_candidate", task_type="paper_lineage_search", priority="p1", query="candidate")
        conn.execute("UPDATE exploration_tasks SET status='queued' WHERE id='task_queued'")
        conn.commit()

        def fake_provider(query: str, *, max_results: int = 5) -> list[dict[str, object]]:
            return [
                {
                    "provider": "fixture_provider",
                    "title": f"Evidence for {query}",
                    "url": f"https://example.com/{query}",
                    "summary": "Evidence result.",
                    "source_type": "paper_index",
                    "raw": _verified_raw(query),
                    "published_at": "2026-06-09",
                    "score_hint": 0.8,
                }
            ]

        monkeypatch.setattr(
            "getinfo.intelligence.exploration_loop.PROVIDERS",
            {name: fake_provider for name in ("brave_web", "hn_algolia", "github_repos", "arxiv_api", "openalex")},
        )
        _install_successful_exploration_ai(monkeypatch)
        result = run_exploration_loop(
            conn,
            run_id="execute_queued_test",
            artifact_dir=tmp_path,
            limit=10,
            max_rounds=1,
            max_results_per_provider=1,
            require_queued=True,
            artifact_slug="execute_source_universe_exploration",
        )
        statuses = {
            row["id"]: row["status"]
            for row in conn.execute("SELECT id, status FROM exploration_tasks ORDER BY id").fetchall()
        }
        trace_path = tmp_path / "deep-research-trace.json"
        step_trace_path = tmp_path / "deep-research-trace-execute_source_universe_exploration.json"
        finalized_run = json.loads(
            conn.execute(
                "SELECT raw_json FROM exploration_runs WHERE run_id=? AND task_id=?",
                ("execute_queued_test", "task_queued"),
            ).fetchone()[0]
        )

    assert result["inspected"] == 1
    assert result["completed"] == 1
    assert result["blocked"] == 0
    assert statuses["task_queued"] == "completed"
    assert statuses["task_candidate"] == "candidate"
    assert trace_path.exists()
    assert step_trace_path.exists()
    trace = json.loads(trace_path.read_text(encoding="utf-8"))
    step_trace = json.loads(step_trace_path.read_text(encoding="utf-8"))
    assert trace["status"] == "pass"
    assert trace["run_id"] == "execute_queued_test"
    assert step_trace == trace
    assert trace["loop_type"] == "multi_round_search_critique_synthesis"
    assert trace["completed"] == 1
    assert trace["round_count"] >= 1
    assert trace["inserted_event_count"] >= 1
    assert finalized_run["execution_claim"]["final_status"] == "completed"
    assert finalized_run["execution_claim"]["finalized_at"]


def test_exploration_loop_requeues_transient_model_block_after_new_health_receipt(
    tmp_path: Path, monkeypatch
) -> None:
    health_path = tmp_path / "provider-health.json"
    health_path.write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "receipts": [
                    {
                        "provider": "cpa_chatgpt",
                        "model": "gpt-5.6-sol",
                        "binding": "fixture-binding",
                        "status": "completed",
                        "error_type": None,
                        "verified_capabilities": ["structured_output"],
                        "at": "2026-07-22T20:50:00+00:00",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("GETINFO_PROVIDER_HEALTH_PATH", str(health_path))
    _install_successful_exploration_ai(monkeypatch)
    with _conn(tmp_path) as conn:
        # The contract runner uses sqlite3's default tuple rows. Exercise the
        # recovery path with the production connection shape, not only Row.
        conn.row_factory = None
        _insert_task(
            conn,
            task_id="task_model_recovery",
            task_type="paper_lineage_search",
            priority="p0",
            query="recovered model task",
        )
        conn.execute(
            "UPDATE exploration_tasks SET status='blocked' WHERE id='task_model_recovery'"
        )
        conn.execute(
            """
            INSERT INTO exploration_runs
              (id, run_id, task_id, topic_id, status, source_mode, started_at,
               finished_at, raw_json)
            VALUES (?, ?, ?, ?, 'blocked', 'multi_round_provider_router', ?, ?, ?)
            """,
            (
                "exploration_run_model_recovery",
                "model_recovery_run",
                "task_model_recovery",
                "topic_scheduler",
                "2026-07-22T20:40:00+00:00",
                "2026-07-22T20:45:00+00:00",
                json.dumps(
                    {
                        "investigation_receipt": {
                            "status": "blocked_model_unavailable",
                            "critic_receipt": {
                                "status": "blocked",
                                "error_type": "all_compatible_models_failed:http_502",
                            },
                        }
                    }
                ),
            ),
        )
        conn.commit()

        def fake_provider(query: str, *, max_results: int = 5) -> list[dict[str, object]]:
            return [
                {
                    "provider": "fixture_provider",
                    "title": "Recovered evidence",
                    "url": "https://example.com/recovered-evidence",
                    "summary": "Verified evidence after transient provider recovery.",
                    "source_type": "paper_index",
                    "raw": _verified_raw(query),
                    "published_at": "2026-07-22",
                    "score_hint": 0.9,
                }
            ]

        monkeypatch.setattr(
            "getinfo.intelligence.exploration_loop.PROVIDERS",
            {
                name: fake_provider
                for name in (
                    "brave_web",
                    "hn_algolia",
                    "github_repos",
                    "arxiv_api",
                    "openalex",
                )
            },
        )
        result = run_exploration_loop(
            conn,
            run_id="model_recovery_run",
            artifact_dir=tmp_path,
            limit=1,
            max_rounds=1,
            max_results_per_provider=1,
            require_queued=True,
        )
        row = conn.execute(
            "SELECT status, task_json FROM exploration_tasks WHERE id='task_model_recovery'"
        ).fetchone()

    assert result["recovered_model_task_count"] == 1
    assert result["completed"] == 1
    assert row[0] == "completed"
    recovery = json.loads(row[1])["model_recovery"]
    assert recovery["retry_count"] == 1
    assert recovery["health_receipt_at"] == "2026-07-22T20:50:00+00:00"


def test_exploration_loop_keeps_model_blocked_without_new_health_receipt(
    tmp_path: Path, monkeypatch
) -> None:
    health_path = tmp_path / "provider-health.json"
    health_path.write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "receipts": [
                    {
                        "provider": "cpa_chatgpt",
                        "model": "gpt-5.6-sol",
                        "binding": "fixture-binding",
                        "status": "completed",
                        "verified_capabilities": ["structured_output"],
                        "at": "2026-07-22T20:40:00+00:00",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("GETINFO_PROVIDER_HEALTH_PATH", str(health_path))
    with _conn(tmp_path) as conn:
        _insert_task(
            conn,
            task_id="task_model_still_blocked",
            task_type="paper_lineage_search",
            priority="p0",
        )
        conn.execute(
            "UPDATE exploration_tasks SET status='blocked' WHERE id='task_model_still_blocked'"
        )
        conn.execute(
            """
            INSERT INTO exploration_runs
              (id, run_id, task_id, topic_id, status, source_mode, started_at,
               finished_at, raw_json)
            VALUES (?, ?, ?, ?, 'blocked', 'multi_round_provider_router', ?, ?, ?)
            """,
            (
                "exploration_run_model_still_blocked",
                "model_still_blocked_run",
                "task_model_still_blocked",
                "topic_scheduler",
                "2026-07-22T20:42:00+00:00",
                "2026-07-22T20:45:00+00:00",
                json.dumps(
                    {
                        "investigation_receipt": {
                            "status": "blocked_model_unavailable"
                        }
                    }
                ),
            ),
        )
        conn.commit()

        result = run_exploration_loop(
            conn,
            run_id="model_still_blocked_run",
            artifact_dir=tmp_path,
            limit=1,
            require_queued=True,
        )
        status = conn.execute(
            "SELECT status FROM exploration_tasks WHERE id='task_model_still_blocked'"
        ).fetchone()[0]

    assert result["recovered_model_task_count"] == 0
    assert result["inspected"] == 0
    assert status == "blocked"


def test_stale_evidence_policy_block_is_requeued_once(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        _insert_task(
            conn,
            task_id="task_stale_evidence_policy",
            task_type="source_document_reread",
            priority="p0",
            query="Read arXiv:2601.00227v1 exactly",
        )
        conn.execute(
            "UPDATE exploration_tasks SET status='blocked' "
            "WHERE id='task_stale_evidence_policy'"
        )
        conn.execute(
            """
            INSERT INTO exploration_runs
              (id, run_id, task_id, topic_id, status, source_mode, started_at,
               finished_at, raw_json)
            VALUES (?, ?, ?, ?, 'blocked', 'multi_round_provider_router', ?, ?, ?)
            """,
            (
                "exploration_run_stale_evidence_policy",
                "stale_evidence_policy_run",
                "task_stale_evidence_policy",
                "topic_scheduler",
                "2026-07-24T04:00:00+00:00",
                "2026-07-24T04:01:00+00:00",
                json.dumps(
                    {
                        "investigation_receipt": {
                            "contract_id": (
                                "legacy_exploration:v3:source_document_reread:"
                                "task_stale_evidence_policy"
                            ),
                            "status": "blocked_missing_evidence",
                            "stop_reason": "insufficient_independent_sources",
                        }
                    }
                ),
            ),
        )
        conn.commit()

        first = exploration_loop._requeue_tasks_after_investigation_policy_upgrade(
            conn,
            topic_ids=("topic_scheduler",),
            generated_by=None,
            origin_run_id=None,
        )
        second = exploration_loop._requeue_tasks_after_investigation_policy_upgrade(
            conn,
            topic_ids=("topic_scheduler",),
            generated_by=None,
            origin_run_id=None,
        )
        row = conn.execute(
            "SELECT status, task_json FROM exploration_tasks "
            "WHERE id='task_stale_evidence_policy'"
        ).fetchone()

    assert len(first) == 1
    assert first[0]["previous_policy_version"] == "v3"
    assert first[0]["current_policy_version"] == (
        exploration_loop._LEGACY_EXPLORATION_POLICY_VERSION
    )
    assert second == []
    assert row[0] == "queued"
    recovery = json.loads(row[1])["investigation_policy_recovery"]
    assert recovery["retry_count"] == 1
    assert recovery["current_policy_version"] == (
        exploration_loop._LEGACY_EXPLORATION_POLICY_VERSION
    )


def test_paper_fulltext_backfill_uses_publication_seed_when_providers_empty(tmp_path: Path, monkeypatch) -> None:
    _install_successful_exploration_ai(monkeypatch)
    with _conn(tmp_path) as conn:
        _insert_task(
            conn,
            task_id="task_paper_fulltext",
            task_type="paper_fulltext_backfill",
            priority="p0",
            query="Deontic Policies for Runtime Governance full text",
            task_json={
                "generated_by": "report-promotion-gate-v1",
                "provider_hints": ["arxiv_api", "openalex", "github_repos"],
                "publication": {
                    "publication_id": "pub_runtime",
                    "title": "Deontic Policies for Runtime Governance of Agentic AI Systems",
                    "canonical_url": "https://arxiv.org/abs/2606.19464",
                    "pdf_url": "https://arxiv.org/pdf/2606.19464",
                    "published_at": "2026-06-20",
                    "authors": ["Anupam Joshi", "Tim Finin"],
                },
            },
        )
        conn.execute("UPDATE exploration_tasks SET status='queued' WHERE id='task_paper_fulltext'")
        conn.commit()

        def empty_provider(query: str, *, max_results: int = 5) -> list[dict[str, object]]:
            return []

        monkeypatch.setattr(
            "getinfo.intelligence.exploration_loop.PROVIDERS",
            {name: empty_provider for name in ("brave_web", "hn_algolia", "github_repos", "arxiv_api", "openalex")},
        )
        result = run_exploration_loop(
            conn,
            run_id="paper_fulltext_seed_test",
            artifact_dir=tmp_path,
            limit=5,
            max_rounds=1,
            max_results_per_provider=1,
            require_queued=True,
            artifact_slug="paper-fulltext-seed",
        )
        rows = conn.execute(
            """
            SELECT re.url, ne.normalized_json
            FROM normalized_events ne
            JOIN raw_events re ON re.id = ne.raw_event_id
            WHERE json_extract(ne.normalized_json, '$.exploration_task_id') = 'task_paper_fulltext'
            ORDER BY re.url
            """
        ).fetchall()
        artifact_count = conn.execute(
            "SELECT COUNT(*) FROM artifacts WHERE run_id='paper_fulltext_seed_test'"
        ).fetchone()[0]

    assert result["completed"] == 0
    assert result["blocked"] == 1
    assert result["inserted_event_count"] >= 2
    urls = {row["url"] for row in rows}
    assert "https://arxiv.org/abs/2606.19464" in urls
    assert "https://arxiv.org/pdf/2606.19464" in urls
    layers_by_url = {row["url"]: json.loads(row["normalized_json"])["layer"] for row in rows}
    assert layers_by_url["https://arxiv.org/abs/2606.19464"] == "fact"
    assert layers_by_url["https://arxiv.org/pdf/2606.19464"] == "fact"
    assert artifact_count >= 2


def test_finance_policy_backfill_uses_source_record_seed_when_providers_empty(tmp_path: Path, monkeypatch) -> None:
    _install_successful_exploration_ai(monkeypatch)
    with _conn(tmp_path) as conn:
        _insert_task(
            conn,
            task_id="task_finance_seed",
            task_type="finance_policy_backfill",
            priority="p0",
            query="NVIDIA earnings capex guidance AI infrastructure supply chain rates tax accounting",
            task_json={
                "generated_by": "report-promotion-gate-v1",
                "provider_hints": ["brave_web", "market_data", "sec_filings", "company_ir"],
                "source_record_id": "norm_market_fixture",
                "source_record_title": "NVIDIA",
                "source_record_url": "https://finance.yahoo.com/quote/NVDA",
                "source_record": {
                    "normalized_event_id": "norm_market_fixture",
                    "title": "NVIDIA",
                    "source_url": "https://finance.yahoo.com/quote/NVDA",
                    "source_type": "market_quote",
                    "summary": "NVIDIA: 210.69 USD (+2.95%). AI infrastructure bellwether market move.",
                    "published_at": "2026-06-20",
                },
                "required_evidence": [
                    "price or market snapshot",
                    "earnings/capex/guidance evidence",
                    "supply-chain or AI infrastructure evidence",
                    "rates/liquidity/tax/accounting context",
                    "explicit catalyst_chain and verification_tasks",
                ],
            },
        )
        conn.execute("UPDATE exploration_tasks SET status='queued' WHERE id='task_finance_seed'")
        conn.commit()

        def empty_provider(query: str, *, max_results: int = 5) -> list[dict[str, object]]:
            return []

        monkeypatch.setattr(
            "getinfo.intelligence.exploration_loop.PROVIDERS",
            {name: empty_provider for name in ("brave_web", "hn_algolia", "github_repos", "arxiv_api", "openalex")},
        )
        result = run_exploration_loop(
            conn,
            run_id="finance_policy_seed_test",
            artifact_dir=tmp_path,
            limit=5,
            max_rounds=1,
            max_results_per_provider=1,
            require_queued=True,
            generated_by="report-promotion-gate-v1",
            artifact_slug="finance-policy-seed",
        )
        grounding = ensure_source_documents(
            conn,
            run_id="finance_policy_seed_test",
            artifact_dir=tmp_path,
            max_documents=20,
        )
        rows = conn.execute(
            """
            SELECT re.url, ne.normalized_json
            FROM normalized_events ne
            JOIN raw_events re ON re.id = ne.raw_event_id
            WHERE json_extract(ne.normalized_json, '$.exploration_task_id') = 'task_finance_seed'
            ORDER BY re.url
            """
        ).fetchall()
        alias_documents = conn.execute(
            """
            SELECT COUNT(*)
            FROM source_documents
            WHERE normalized_event_id = 'norm_market_fixture'
              AND extraction_method = 'markdown_artifact_record_repair_alias'
            """
        ).fetchone()[0]
        alias_chunks = conn.execute(
            """
            SELECT COUNT(*)
            FROM document_chunks dc
            JOIN source_documents sd ON sd.id = dc.document_id
            WHERE sd.normalized_event_id = 'norm_market_fixture'
              AND sd.extraction_method = 'markdown_artifact_record_repair_alias'
            """
        ).fetchone()[0]

    assert result["completed"] == 0
    assert result["blocked"] == 1
    assert result["inserted_event_count"] >= 1
    assert grounding["document_count"] >= 1
    assert alias_documents >= 1
    assert alias_chunks >= 1
    urls = {row["url"] for row in rows}
    assert "https://finance.yahoo.com/quote/NVDA" in urls
    payloads = [json.loads(row["normalized_json"]) for row in rows]
    seed_payload = next(item for item in payloads if item["source_type"] == "market_quote")
    assert seed_payload["layer"] == "fact"
    assert seed_payload["source_record_id"] == "norm_market_fixture"
    assert seed_payload["record_repair_task_type"] == "finance_policy_backfill"


def test_finance_policy_backfill_reflows_into_daily_heavy_finance_links(tmp_path: Path, monkeypatch) -> None:
    _install_successful_exploration_ai(monkeypatch)
    with _conn(tmp_path) as conn:
        _insert_task(
            conn,
            task_id="task_finance_seed",
            task_type="finance_policy_backfill",
            priority="p0",
            query="NVIDIA earnings capex guidance AI infrastructure supply chain rates tax accounting",
            task_json={
                "generated_by": "report-promotion-gate-v1",
                "provider_hints": ["brave_web"],
                "source_record_id": "norm_market_fixture",
                "source_record_title": "NVIDIA",
                "source_record_url": "https://finance.yahoo.com/quote/NVDA",
                "source_record": {
                    "normalized_event_id": "norm_market_fixture",
                    "title": "NVIDIA",
                    "source_url": "https://finance.yahoo.com/quote/NVDA",
                    "source_type": "market_quote",
                    "summary": (
                        "NVIDIA market snapshot needs earnings, capex, cloud contracts, GPU supply-chain, "
                        "rates, tax accounting, layoffs, shareholder pressure, and AI infrastructure verification."
                    ),
                    "published_at": "2026-06-20",
                },
            },
        )
        conn.execute("UPDATE exploration_tasks SET status='queued' WHERE id='task_finance_seed'")
        conn.commit()

        def empty_provider(query: str, *, max_results: int = 5) -> list[dict[str, object]]:
            return []

        monkeypatch.setattr(
            "getinfo.intelligence.exploration_loop.PROVIDERS",
            {name: empty_provider for name in ("brave_web", "hn_algolia", "github_repos", "arxiv_api", "openalex")},
        )
        exploration = run_exploration_loop(
            conn,
            run_id="finance_policy_daily_heavy_test",
            artifact_dir=tmp_path,
            limit=5,
            max_rounds=1,
            max_results_per_provider=1,
            require_queued=True,
            generated_by="report-promotion-gate-v1",
            artifact_slug="finance-policy-daily-heavy",
        )
        grounding = ensure_source_documents(
            conn,
            run_id="finance_policy_daily_heavy_test",
            artifact_dir=tmp_path,
            max_documents=20,
        )
        analysis = run_daily_heavy_analysis(
            conn,
            run_id="finance_policy_daily_heavy_test",
            artifact_dir=tmp_path,
            top_clusters=1,
            ai_mode="off",
        )
        row = conn.execute(
            """
            SELECT artifact_json
            FROM analysis_artifacts
            WHERE topic_id='topic_scheduler'
            ORDER BY updated_at DESC
            LIMIT 1
            """
        ).fetchone()

        assert exploration["completed"] == 0
        assert exploration["blocked"] == 1
    assert grounding["chunk_count"] >= 1
    assert analysis["analysis_artifact_count"] == 0
    assert analysis["diagnostic_artifact_count"] == 1
    assert row is not None
    artifact = json.loads(row["artifact_json"])
    finance = artifact["finance_policy_links"]
    assert finance["market_snapshots"]
    assert finance["catalyst_chain"]
    assert finance["verification_tasks"]
    assert {"rates", "tax_accounting", "labor", "capex", "supply_chain", "shareholder_pressure"} & set(finance["policy_terms"])
    assert artifact["source_document_context"]["chunk_count"] >= 1


def test_finance_policy_backfill_ai_refinement_promotes_formal_finance_report(
    tmp_path: Path, monkeypatch
) -> None:
    _install_successful_exploration_ai(monkeypatch)
    run_id = "finance_policy_report_reflow_test"
    project_root = tmp_path
    artifact_dir = project_root / "artifacts" / "runs" / "2026-06-20" / run_id
    (project_root / "config").mkdir()
    artifact_dir.mkdir(parents=True)
    output_products_src = Path.cwd() / "config" / "output-products.yaml"
    (project_root / "config" / "output-products.yaml").write_text(
        output_products_src.read_text(encoding="utf-8"),
        encoding="utf-8",
    )

    with _conn(tmp_path) as conn:
        conn.execute(
            """
            INSERT INTO sources (id, name, type, platform, status, tier, raw_json)
            VALUES ('src_market_fixture', 'Market Fixture', 'market_data', 'yahoo_finance', 'active', 1, '{}')
            ON CONFLICT(id) DO NOTHING
            """
        )
        conn.execute(
            """
            INSERT INTO raw_events (id, source_id, url, title, fetched_at, provenance_json, raw_json)
            VALUES ('raw_market_fixture', 'src_market_fixture', 'https://finance.yahoo.com/quote/NVDA',
                    'NVIDIA', ?, '{}', '{}')
            """,
            (utc_now(),),
        )
        conn.execute(
            """
            INSERT INTO normalized_events (id, raw_event_id, canonical_url, fingerprint, normalized_json)
            VALUES ('norm_market_fixture', 'raw_market_fixture', 'https://finance.yahoo.com/quote/NVDA',
                    'fp_market_fixture', ?)
            """,
            (
                json.dumps(
                    {
                        "title": "NVIDIA",
                        "summary": (
                            "NVIDIA: 210.69 USD (+2.95%). This is only a market snapshot until "
                            "earnings, capex, cloud demand, supply-chain, rates, tax/accounting, and "
                            "shareholder-pressure evidence are connected."
                        ),
                        "topic_ids": ["topic_scheduler"],
                        "source_type": "market_quote",
                        "source_platform": "yahoo_finance",
                        "published_at": "2026-06-20T14:30:00Z",
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        conn.execute(
            """
            INSERT INTO candidate_items
              (id, candidate_type, ref_type, ref_id, fingerprint, status, priority,
               evidence_json, evidence_count, first_seen_at, last_seen_at)
            VALUES ('cand_market_fixture', 'event', 'normalized_event', 'norm_market_fixture',
                    'fp_market_fixture', 'accepted', 'p1', '{}', 1, ?, ?)
            """,
            (utc_now(), utc_now()),
        )
        conn.execute(
            """
            INSERT INTO signal_scores
              (id, candidate_id, run_id, algorithm_version, features_json, final_score,
               noise_penalty, llm_adjustment, llm_review_json, explanation, status, created_at)
            VALUES ('score_market_fixture', 'cand_market_fixture', ?, 'signal-ranker-v1',
                    '{}', 82.0, 0, 0, NULL, 'fixture', 'accepted', ?)
            """,
            (run_id, utc_now()),
        )
        conn.execute(
            """
            INSERT INTO signal_events (id, normalized_event_id, branch, score, signal_json)
            VALUES ('sig_market_fixture', 'norm_market_fixture', 'daily_brief', 82.0, ?)
            """,
            (
                json.dumps(
                    {"fact_status": "market_snapshot_requires_cross_check"},
                    ensure_ascii=False,
                    sort_keys=True,
                ),
            ),
        )
        conn.execute(
            """
            INSERT INTO topic_evidence
              (id, topic_id, evidence_type, ref_id, source_id, evidence_url, strength,
               layer, privacy_level, observed_at, raw_json)
            VALUES ('topic_evidence_market_fixture', 'topic_scheduler', 'normalized_event',
                    'norm_market_fixture', 'src_market_fixture',
                    'https://finance.yahoo.com/quote/NVDA', 82, 'fact', 'public', ?, '{}')
            """,
            (utc_now(),),
        )
        _insert_task(
            conn,
            task_id="task_finance_seed",
            task_type="finance_policy_backfill",
            priority="p0",
            query="NVIDIA earnings capex guidance AI infrastructure supply chain rates Section 174 shareholder pressure",
            task_json={
                "generated_by": "report-promotion-gate-v1",
                "provider_hints": ["brave_web"],
                "source_record_id": "norm_market_fixture",
                "source_record_title": "NVIDIA",
                "source_record_url": "https://finance.yahoo.com/quote/NVDA",
                "source_record": {
                    "normalized_event_id": "norm_market_fixture",
                    "title": "NVIDIA",
                    "source_url": "https://finance.yahoo.com/quote/NVDA",
                    "source_type": "market_quote",
                    "summary": (
                        "NVIDIA market snapshot requires a catalyst chain across earnings, capex, "
                        "cloud contracts, GPU supply-chain, rates, tax/accounting, layoffs, and "
                        "shareholder pressure before becoming a finance intelligence card."
                    ),
                    "published_at": "2026-06-20",
                },
            },
        )
        conn.execute("UPDATE exploration_tasks SET status='queued' WHERE id='task_finance_seed'")
        conn.commit()

        def empty_provider(query: str, *, max_results: int = 5) -> list[dict[str, object]]:
            return []

        finance_links = {
            "summary": (
                "NVIDIA 这条信号只有在把股价变动连接到 hyperscaler AI capex、GPU supply、"
                "earnings guidance、rates/liquidity、Section 174 tax/accounting 和 shareholder "
                "pressure 后，才是可用于研究和投资判断的 finance intelligence。"
            ),
            "market_snapshots": [
                {
                    "title": "NVIDIA",
                    "symbol": "NVDA",
                    "change_percent": 2.95,
                    "source_url": "https://finance.yahoo.com/quote/NVDA",
                    "ai_infra_role": "AI accelerator and datacenter capex bellwether",
                }
            ],
            "catalyst_chain": [
                {
                    "step": "market_move_to_company_fundamentals",
                    "question": "Check whether the move is supported by earnings guidance, cloud capex orders, GPU supply constraints, or datacenter deployment evidence.",
                    "evidence_status": "needs_independent_cross_check",
                },
                {
                    "step": "macro_policy_pressure",
                    "question": "Compare the move with rates, dollar liquidity, Section 174 R&D capitalization pressure, layoffs, and shareholder-margin pressure.",
                    "evidence_status": "needs_independent_cross_check",
                },
            ],
            "verification_tasks": [
                "Read NVIDIA IR, latest earnings call, capex/order commentary, and hyperscaler capex filings.",
                "Compare NVDA with AMD, TSMC, ASML, cloud names, semiconductor index, rates, and dollar liquidity.",
            ],
            "policy_terms": ["rates", "tax_accounting", "capex", "supply_chain", "shareholder_pressure"],
            "risks": [
                "A quote page cannot prove AI demand causality; the report must separate price action from verified catalyst evidence."
            ],
        }

        def fake_quality_checked_agent(**kwargs):
            fallback = dict(kwargs.get("fallback") or {})
            if kwargs.get("agent_id") == "record_research_invention_agent":
                record_payload = {
                    "mechanism_explanation": (
                        "The record should be analyzed as a causal market-intelligence chain: start from the "
                        "quote, test company fundamentals, then compare macro liquidity, tax/accounting, labor, "
                        "and supply-chain explanations before drawing AI-infra conclusions."
                    ),
                    "research_problem_reframe": {
                        "domain": "AI infrastructure finance",
                        "research_question": "Can a single AI-linked equity move be decomposed into company, macro-policy, supply-chain, and AI-demand catalysts?",
                    },
                    "novelty_gap_map": {
                        "gaps": [
                            "Daily market snapshots often skip the causal distinction between price action and verified AI demand.",
                            "Section 174/tax-accounting pressure and shareholder margin demands are rarely linked to AI labor/capex narratives in one artifact.",
                        ],
                        "ignored_variables": [
                            "rates",
                            "tax accounting",
                            "cloud capex",
                            "GPU supply",
                            "shareholder pressure",
                        ],
                    },
                    "method_transfer_candidates": [
                        {
                            "target_domain": "AI infra watchlist",
                            "how_to_try": "Apply the same catalyst-chain grid to AMD, TSMC, ASML, cloud capex, and CoreWeave-style infra signals.",
                        }
                    ],
                    "invention_hypotheses": [
                        {
                            "title": "AI equity moves need catalyst-chain decomposition.",
                            "claim": "A finance brief is more useful when each market move is scored by company, macro, policy, and AI-infra evidence rather than headline price action.",
                            "evidence_ids": ["norm_market_fixture"],
                            "confidence": 0.67,
                        }
                    ],
                    "experiment_blueprints": [
                        {
                            "tier": "smoke_test",
                            "title": "AI infra catalyst-chain scoring grid",
                            "dataset": "Ten AI-linked equity moves plus earnings, capex, rates, and supply-chain evidence.",
                            "minimal_experiment": "Score each move across company, macro, policy, and AI-demand evidence, then compare with a price-only baseline.",
                            "evaluation_metric": "next-week explanation stability and catalyst verification rate",
                            "falsification_criteria": "The catalyst grid does not explain moves better than price-only clustering.",
                        }
                    ],
                    "finance_policy_links": finance_links,
                    "failure_modes": [
                        {
                            "mode": "price_action_as_causality",
                            "description": "Treating a quote move as proof of AI demand would overstate the evidence.",
                        }
                    ],
                    "next_exploration_tasks": [],
                    "_ai": {"status": "pass", "provider": "fixture"},
                    "_quality": {
                        "status": "pass",
                        "semantic_status": "pass",
                        "semantic_score": 0.9,
                    },
                }
                records = kwargs["evidence_pack"]["records"]
                return {
                    "record_insights": [
                        {
                            **record_payload,
                            "normalized_event_id": record["record"]["normalized_event_id"],
                        }
                        for record in records
                    ],
                    "_ai": {"status": "pass", "provider": "fixture"},
                    "_quality": {
                        "status": "pass",
                        "semantic_status": "pass",
                        "semantic_score": 0.9,
                    },
                }
            return {
                **fallback,
                "_ai": {"status": "pass", "provider": "fixture"},
                "_quality": {
                    "status": "pass",
                    "semantic_status": "pass",
                    "semantic_score": 0.9,
                },
            }

        def fake_expert_lens_depth(**kwargs):
            return {
                "status": "pass",
                "overall_score": 9.7,
                "artifact_excerpt": {
                    "research_problem_reframe": "Turn the finance signal into a falsifiable catalyst-chain research object.",
                    "invention_hypotheses": [
                        {"title": "Catalyst-chain scoring improves AI infra finance notes."}
                    ],
                    "experiment_blueprints": [
                        {
                            "title": "Finance catalyst-chain ablation",
                            "minimal_experiment": "Compare price-only notes against catalyst-chain notes.",
                            "metric": "explanation stability",
                        }
                    ],
                },
                "cross_lens_debate": {
                    "consensus": [{"point": "Use finance evidence as a research object, not a price headline."}],
                    "combined_experiments": [{"title": "Catalyst-chain scoring grid"}],
                    "blind_spots": [],
                    "rejected_claims": [],
                },
            }

        monkeypatch.setattr(
            "getinfo.intelligence.exploration_loop.PROVIDERS",
            {name: empty_provider for name in ("brave_web", "hn_algolia", "github_repos", "arxiv_api", "openalex")},
        )
        monkeypatch.setattr("getinfo.intelligence.daily_heavy.run_quality_checked_ai_agent", fake_quality_checked_agent)
        monkeypatch.setattr("getinfo.intelligence.daily_heavy._run_topic_expert_lens_depth", fake_expert_lens_depth)

        exploration = run_exploration_loop(
            conn,
            run_id=run_id,
            artifact_dir=artifact_dir,
            limit=5,
            max_rounds=1,
            max_results_per_provider=1,
            require_queued=True,
            generated_by="report-promotion-gate-v1",
            artifact_slug="finance-policy-formal-report",
        )
        grounding = ensure_source_documents(conn, run_id=run_id, artifact_dir=artifact_dir, max_documents=20)
        analysis = run_daily_heavy_analysis(conn, run_id=run_id, artifact_dir=artifact_dir, top_clusters=1, ai_mode="dynamic")
        report = build_report_family(
            conn,
            run_id=run_id,
            artifact_dir=artifact_dir,
            project_root=project_root,
            products_path=project_root / "config" / "output-products.yaml",
            product_ids=("ai_daily_brief_obsidian_private",),
        )
        artifact_row = conn.execute(
            """
            SELECT artifact_json
            FROM analysis_artifacts
            WHERE topic_id='topic_scheduler'
            ORDER BY updated_at DESC
            LIMIT 1
            """
        ).fetchone()

    assert exploration["completed"] == 0
    assert exploration["blocked"] == 1
    assert grounding["chunk_count"] >= 1
    assert analysis["analysis_artifact_count"] == 0
    assert analysis["diagnostic_artifact_count"] == 1
    artifact = json.loads(artifact_row["artifact_json"]) if artifact_row else {}
    record_insight = artifact.get("record_insights", {}).get("norm_market_fixture", {})
    assert record_insight.get("_generation", {}).get("source") == "live_ai_record_refinement"
    assert record_insight.get("finance_policy_links", {}).get("catalyst_chain")

    text = (Path(report["report_dir"]) / "ai-daily-brief.obsidian-private.zh.md").read_text(encoding="utf-8")
    finance_block = text[text.index("### Finance Info") :]
    assert "### 1. NVIDIA" in finance_block
    assert "#### 可能的 catalyst chain" in finance_block
    assert "Section 174" in finance_block
    assert "缺金融/政策因果链" not in finance_block
    assert "[NVIDIA](https://finance.yahoo.com/quote/NVDA)" in finance_block


def test_run_exploration_loop_accepts_default_sqlite_tuple_rows(tmp_path: Path, monkeypatch) -> None:
    _install_successful_exploration_ai(monkeypatch)
    db = tmp_path / "tuple-rows.sqlite"
    init_sqlite(db)
    conn = sqlite3.connect(db)
    try:
        conn.execute(
            """
            INSERT INTO research_topics (id, title, status, priority, raw_json, created_at, updated_at)
            VALUES ('topic_tuple_rows', 'Tuple Row Topic', 'active', 'p0', '{}', ?, ?)
            """,
            (utc_now(), utc_now()),
        )
        conn.execute(
            """
            INSERT INTO exploration_tasks
              (id, topic_id, parent_hypothesis_id, task_type, status, priority, privacy_scope,
               query, rationale, task_json, created_at, updated_at)
            VALUES ('task_tuple_rows', 'topic_tuple_rows', NULL, 'expert_corpus_backfill',
                    'queued', 'p0', 'public', 'tuple row expert corpus',
                    'Verify contract-runner default sqlite rows.', ?, ?, ?)
            """,
            (
                json.dumps(
                    {
                        "generated_by": "expert_corpus.activate",
                        "lens_id": "minimal_builder_systems_lens",
                        "source_person_id": "person_andrej_karpathy",
                        "source_ids": ["src_karpathy_homepage"],
                        "provider_hints": ["github_repos"],
                    },
                    ensure_ascii=False,
                ),
                utc_now(),
                utc_now(),
            ),
        )
        conn.commit()

        def fake_provider(query: str, *, max_results: int = 5) -> list[dict[str, object]]:
            return [
                {
                    "provider": "github_repos",
                    "title": f"Tuple row evidence for {query}",
                    "url": "https://example.com/tuple-row-evidence",
                    "summary": "Evidence with implementation, benchmark, and reproducibility details.",
                    "source_type": "github_repo",
                    "raw": _verified_raw(query),
                    "published_at": "2026-06-18",
                    "score_hint": 0.8,
                }
            ]

        monkeypatch.setattr(
            "getinfo.intelligence.exploration_loop.PROVIDERS",
            {name: fake_provider for name in ("brave_web", "hn_algolia", "github_repos", "arxiv_api", "openalex")},
        )
        result = run_exploration_loop(
            conn,
            run_id="tuple_row_exploration_test",
            artifact_dir=tmp_path,
            limit=1,
            max_rounds=1,
            max_results_per_provider=1,
            require_queued=True,
            ai_mode="off",
            generated_by="expert_corpus.activate",
        )
        status = conn.execute("SELECT status FROM exploration_tasks WHERE id='task_tuple_rows'").fetchone()[0]
    finally:
        conn.close()

    assert result["status"] == "pass"
    assert result["completed"] == 1
    assert result["blocked"] == 0
    assert status == "completed"


def test_exploration_loop_defers_queued_tasks_when_wall_budget_exhausts(tmp_path: Path, monkeypatch) -> None:
    _install_successful_exploration_ai(monkeypatch)
    with _conn(tmp_path) as conn:
        _insert_task(conn, task_id="task_first", task_type="paper_lineage_search", priority="p0", query="first research task")
        _insert_task(conn, task_id="task_second", task_type="paper_lineage_search", priority="p1", query="second research task")
        conn.execute("UPDATE exploration_tasks SET status='queued'")
        conn.commit()

        def fake_provider(query: str, *, max_results: int = 5) -> list[dict[str, object]]:
            return [
                {
                    "provider": "fixture_provider",
                    "title": f"Evidence for {query}",
                    "url": f"https://example.com/{query.replace(' ', '-')}",
                    "summary": "Evidence result with paper, implementation, benchmark, and reproducibility details.",
                    "source_type": "paper_index",
                    "raw": _verified_raw(query),
                    "published_at": "2026-06-18",
                    "score_hint": 0.8,
                }
            ]

        monotonic_values = [0.0, 0.0, 2.0, 2.0, 2.0]
        monkeypatch.setattr(
            "getinfo.intelligence.exploration_loop.time.monotonic",
            lambda: monotonic_values.pop(0) if monotonic_values else 2.0,
        )
        monkeypatch.setattr(
            "getinfo.intelligence.exploration_loop.PROVIDERS",
            {name: fake_provider for name in ("brave_web", "hn_algolia", "github_repos", "arxiv_api", "openalex")},
        )
        result = run_exploration_loop(
            conn,
            run_id="wall_budget_test",
            artifact_dir=tmp_path,
            limit=2,
            max_rounds=1,
            max_results_per_provider=1,
            require_queued=True,
            ai_mode="off",
            max_wall_seconds=1,
        )
        statuses = {
            row["id"]: row["status"]
            for row in conn.execute("SELECT id, status FROM exploration_tasks ORDER BY id").fetchall()
        }
        trace = json.loads((tmp_path / "deep-research-trace.json").read_text(encoding="utf-8"))

    assert result["completed"] == 1
    assert result["wall_time_exhausted"] is True
    assert result["deferred_due_to_wall_time"] == 1
    assert statuses["task_first"] == "completed"
    assert statuses["task_second"] == "queued"
    assert trace["wall_time_exhausted"] is True
    assert trace["deferred_due_to_wall_time"] == 1


def test_exploration_loop_deterministic_synthesis_keeps_continuation_alive(tmp_path: Path, monkeypatch) -> None:
    _install_successful_exploration_ai(
        monkeypatch,
        next_tasks=[
            {
                "task_type": "paper_lineage_search",
                "query": "world model reproduction lineage follow-up evidence code papers contradictions",
                "rationale": "Continue with independently grounded evidence.",
                "priority": "p1",
                "privacy_scope": "public",
            }
        ],
    )
    with _conn(tmp_path) as conn:
        _insert_task(
            conn,
            task_id="task_continue",
            task_type="paper_lineage_search",
            priority="p0",
            query="world model reproduction lineage",
        )
        conn.execute("UPDATE exploration_tasks SET status='queued' WHERE id='task_continue'")
        conn.commit()

        def fake_provider(query: str, *, max_results: int = 5) -> list[dict[str, object]]:
            return [
                {
                    "provider": "fixture_provider",
                    "title": f"Evidence for {query}",
                    "url": f"https://example.com/{query.replace(' ', '-')}",
                    "summary": "Evidence result with paper lineage and implementation hints.",
                    "source_type": "paper_index",
                    "raw": _verified_raw(query),
                    "published_at": "2026-06-09",
                    "score_hint": 0.8,
                }
            ]

        monkeypatch.setattr(
            "getinfo.intelligence.exploration_loop.PROVIDERS",
            {name: fake_provider for name in ("brave_web", "hn_algolia", "github_repos", "arxiv_api", "openalex")},
        )
        result = run_exploration_loop(
            conn,
            run_id="deterministic_continuation_test",
            artifact_dir=tmp_path,
            limit=1,
            max_rounds=1,
            max_results_per_provider=1,
            require_queued=True,
            ai_mode="off",
        )
        child = conn.execute(
            """
            SELECT task_type, status, privacy_scope, query, task_json
            FROM exploration_tasks
            WHERE id != 'task_continue'
            """
        ).fetchone()

    assert result["completed"] == 1
    assert result["generated_task_count"] == 1
    assert child is not None
    assert child["status"] == "queued"
    assert child["privacy_scope"] == "public"
    assert child["task_type"] == "paper_lineage_search"
    assert "world model reproduction lineage" in child["query"]


def test_exploration_loop_normalizes_repeated_followup_queries(tmp_path: Path, monkeypatch) -> None:
    bloated = (
        "AI Infrastructure follow-up evidence code papers contradictions "
        "follow-up evidence code papers contradictions follow-up evidence code papers contradictions"
    )
    _install_successful_exploration_ai(
        monkeypatch,
        next_tasks=[
            {
                "task_type": "neuron_cross_domain_deepening",
                "query": bloated,
                "rationale": "Verify normalized continuation query handling.",
                "priority": "p1",
                "privacy_scope": "public",
            }
        ],
    )
    with _conn(tmp_path) as conn:
        _insert_task(
            conn,
            task_id="task_bloated",
            task_type="neuron_cross_domain_deepening",
            priority="p0",
            query=bloated,
        )
        conn.execute("UPDATE exploration_tasks SET status='queued' WHERE id='task_bloated'")
        conn.commit()

        def fake_provider(query: str, *, max_results: int = 5) -> list[dict[str, object]]:
            return [
                {
                    "provider": "fixture_provider",
                    "title": f"Evidence for {query}",
                    "url": f"https://example.com/{abs(hash(query)) % 100000}",
                    "summary": "Evidence for normalized continuation query.",
                    "source_type": "web_search",
                    "raw": _verified_raw(query),
                    "published_at": "2026-06-17",
                    "score_hint": 0.7,
                }
            ]

        monkeypatch.setattr(
            "getinfo.intelligence.exploration_loop.PROVIDERS",
            {name: fake_provider for name in ("brave_web", "hn_algolia", "github_repos", "arxiv_api", "openalex")},
        )
        result = run_exploration_loop(
            conn,
            run_id="normalize_followup_test",
            artifact_dir=tmp_path,
            limit=1,
            max_rounds=1,
            max_results_per_provider=1,
            require_queued=True,
            ai_mode="off",
        )
        child = conn.execute(
            """
            SELECT query, task_json
            FROM exploration_tasks
            WHERE id != 'task_bloated'
            """
        ).fetchone()

    assert result["generated_task_count"] == 1
    assert child is not None
    assert child["query"].lower().count("follow-up evidence code papers contradictions") == 1
    payload = json.loads(child["task_json"])
    assert payload["query_normalized"] is True
    assert payload["original_query"].lower().count("follow-up evidence code papers contradictions") > 1


def test_person_article_backfill_keeps_checking_for_original_code_lineage_and_reactions(tmp_path: Path, monkeypatch) -> None:
    _install_successful_exploration_ai(monkeypatch, preserve_critic_gaps=True)
    with _conn(tmp_path) as conn:
        _insert_task(
            conn,
            task_id="task_person_article",
            task_type="person_article_backfill",
            priority="p0",
            query="researcher essay agent workflow methodology",
            task_json={
                "research_task_spec": {
                    "task_type": "person_article_backfill",
                    "provider_hints": ["brave_web"],
                    "evidence_expectations": [
                        "author_owned_original_article",
                        "related_project_or_code",
                        "related_paper_or_method_lineage",
                        "downstream_expert_reaction",
                        "actionable_research_or_build_opportunity",
                    ],
                    "output_routes": ["topic_backfill", "people_graph", "research_invention"],
                }
            },
        )
        conn.execute("UPDATE exploration_tasks SET status='queued' WHERE id='task_person_article'")
        conn.commit()

        def fake_provider(query: str, *, max_results: int = 5) -> list[dict[str, object]]:
            return [
                {
                    "provider": "brave_web",
                    "title": "A brief social mention",
                    "url": f"https://example.com/{abs(hash(query)) % 100000}",
                    "summary": "A short vague mention with praise only.",
                    "source_type": "web_search",
                    "raw": _verified_raw(query),
                    "published_at": "2026-06-18",
                    "score_hint": 0.55,
                }
            ]

        monkeypatch.setattr(
            "getinfo.intelligence.exploration_loop.PROVIDERS",
            {name: fake_provider for name in ("brave_web", "hn_algolia", "github_repos", "arxiv_api", "openalex")},
        )
        result = run_exploration_loop(
            conn,
            run_id="person_article_gap_test",
            artifact_dir=tmp_path,
            limit=1,
            max_rounds=1,
            max_results_per_provider=1,
            require_queued=True,
            ai_mode="off",
        )

    assert result["completed"] == 0
    assert result["blocked"] == 1
    events = [
        json.loads(line)
        for line in (tmp_path / "exploration-loop.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    round_event = next(event for event in events if event["event"] == "exploration_round.completed")
    gaps = set(round_event["critique"]["gaps"])
    followups = " ".join(round_event["critique"]["follow_up_queries"]).lower()
    assert "missing_author_owned_original_article" in gaps
    assert "missing_related_project_or_code" in gaps
    assert "missing_related_paper_or_method_lineage" in gaps
    assert "missing_downstream_expert_reaction" in gaps
    assert "missing_actionable_research_or_build_opportunity" in gaps
    assert "original article author homepage" in followups
    assert "github implementation demo code" in followups
    assert "arxiv" in followups


def test_exploration_loop_outputs_are_promoted_to_source_document_chunks(tmp_path: Path, monkeypatch) -> None:
    _install_successful_exploration_ai(monkeypatch)
    with _conn(tmp_path) as conn:
        _insert_task(
            conn,
            task_id="task_grounding",
            task_type="paper_lineage_search",
            priority="p0",
            query="agent workflow reproduction lineage",
        )
        conn.execute("UPDATE exploration_tasks SET status='queued' WHERE id='task_grounding'")
        conn.commit()

        def fake_provider(query: str, *, max_results: int = 5) -> list[dict[str, object]]:
            return [
                {
                    "provider": "fixture_provider",
                    "title": "Exploration evidence with reproducible benchmark",
                    "url": "https://example.com/exploration-grounding",
                    "summary": (
                        "A paper-style evidence result with benchmark, implementation notes, "
                        "and enough original text for document chunk grounding."
                    ),
                    "source_type": "paper_index",
                    "raw": _verified_raw(query),
                    "published_at": "2026-06-09",
                    "score_hint": 0.8,
                }
            ]

        monkeypatch.setattr(
            "getinfo.intelligence.exploration_loop.PROVIDERS",
            {name: fake_provider for name in ("brave_web", "hn_algolia", "github_repos", "arxiv_api", "openalex")},
        )
        exploration = run_exploration_loop(
            conn,
            run_id="exploration_grounding_test",
            artifact_dir=tmp_path,
            limit=1,
            max_rounds=1,
            max_results_per_provider=1,
            require_queued=True,
            ai_mode="off",
        )
        grounding = ensure_source_documents(
            conn,
            run_id="exploration_grounding_test",
            artifact_dir=tmp_path,
            max_documents=20,
        )
        documents = conn.execute(
            """
            SELECT COUNT(*)
            FROM source_documents
            WHERE extraction_method = 'markdown_artifact'
              AND source_url = 'https://example.com/exploration-grounding'
            """
        ).fetchone()[0]
        chunks = conn.execute(
            """
            SELECT COUNT(*)
            FROM document_chunks dc
            JOIN source_documents sd ON sd.id = dc.document_id
            WHERE sd.source_url = 'https://example.com/exploration-grounding'
            """
        ).fetchone()[0]

    assert exploration["completed"] == 1
    assert grounding["document_count"] >= 1
    assert grounding["chunk_count"] >= 1
    assert documents == 1
    assert chunks >= 1


def test_quality_gap_exploration_executes_and_reflows_into_document_chunks(tmp_path: Path, monkeypatch) -> None:
    _install_successful_exploration_ai(monkeypatch)
    with _conn(tmp_path) as conn:
        _insert_task(
            conn,
            task_id="task_quality_gap",
            task_type="finance_policy_backfill",
            priority="p0",
            query="AI capex earnings Section 174 rates supply chain",
            task_json={
                "generated_by": "daily_heavy_quality_gap",
                "required_evidence": ["earnings/capex evidence", "macro rates/tax evidence"],
                "success_criteria": ["collect at least one finance/policy source beyond quote snapshots"],
            },
        )
        schedule = schedule_exploration_backlog(
            conn,
            run_id="quality_gap_reflow_test",
            artifact_dir=tmp_path,
            budget_points=4,
            limit=5,
            execute_private=False,
            generated_by="daily_heavy_quality_gap",
        )

        def fake_provider(query: str, *, max_results: int = 5) -> list[dict[str, object]]:
            return [
                {
                    "provider": "brave_web",
                    "title": "AI capex and tax treatment evidence",
                    "url": "https://example.com/ai-capex-tax",
                    "summary": (
                        "A finance-policy evidence result discussing AI datacenter capex, "
                        "Section 174 R&D capitalization, rates, layoffs, shareholder pressure, "
                        "and GPU supply-chain commitments."
                    ),
                    "source_type": "web_search",
                    "raw": _verified_raw(query),
                    "published_at": "2026-06-20",
                    "score_hint": 0.72,
                }
            ]

        monkeypatch.setattr(
            "getinfo.intelligence.exploration_loop.PROVIDERS",
            {name: fake_provider for name in ("brave_web", "hn_algolia", "github_repos", "arxiv_api", "openalex")},
        )
        exploration = run_exploration_loop(
            conn,
            run_id="quality_gap_reflow_test",
            artifact_dir=tmp_path,
            limit=3,
            max_rounds=1,
            max_results_per_provider=1,
            require_queued=True,
            ai_mode="off",
            generated_by="daily_heavy_quality_gap",
            artifact_slug="execute_quality_gap_exploration",
        )
        grounding = ensure_source_documents(
            conn,
            run_id="quality_gap_reflow_test",
            artifact_dir=tmp_path,
            max_documents=20,
        )
        task_status = conn.execute("SELECT status FROM exploration_tasks WHERE id='task_quality_gap'").fetchone()[0]
        documents = conn.execute(
            """
            SELECT COUNT(*)
            FROM source_documents
            WHERE source_url = 'https://example.com/ai-capex-tax'
            """
        ).fetchone()[0]
        chunks = conn.execute(
            """
            SELECT COUNT(*)
            FROM document_chunks dc
            JOIN source_documents sd ON sd.id = dc.document_id
            WHERE sd.source_url = 'https://example.com/ai-capex-tax'
            """
        ).fetchone()[0]

    assert schedule["queued_count"] == 1
    assert exploration["completed"] == 1
    assert task_status == "completed"
    assert documents >= 1
    assert chunks >= 1
    assert grounding["document_count"] >= 1


def test_record_specific_exploration_reflows_into_source_document_chunks(tmp_path: Path, monkeypatch) -> None:
    _install_successful_exploration_ai(monkeypatch)
    with _conn(tmp_path) as conn:
        _insert_task(
            conn,
            task_id="task_record_specific",
            task_type="record_specific_deepening",
            priority="p0",
            query="DiffusionGemma interpretability transparency evaluation code authors related papers failure cases",
            task_json={
                "generated_by": "daily_heavy_record_insight",
                "source_record_id": "norm_diffusiongemma",
                "source_record_title": "How Transparent is DiffusionGemma?",
                "source_record_url": "https://arxiv.org/abs/2606.20560",
            },
        )
        _insert_task(
            conn,
            task_id="task_other_generator",
            task_type="record_specific_deepening",
            priority="p0",
            query="other source universe task",
            task_json={"generated_by": "source_universe.plan"},
        )
        schedule = schedule_exploration_backlog(
            conn,
            run_id="record_specific_reflow_test",
            artifact_dir=tmp_path,
            budget_points=4,
            limit=10,
            execute_private=False,
            generated_by="daily_heavy_record_insight",
        )

        def fake_provider(query: str, *, max_results: int = 5) -> list[dict[str, object]]:
            return [
                {
                    "provider": "fixture_provider",
                    "title": "DiffusionGemma transparency follow-up evidence",
                    "url": "https://example.com/diffusiongemma-transparency-followup",
                    "summary": (
                        "Follow-up evidence about variable transparency, algorithm transparency, "
                        "latent state probes, debugging failure cases, author context, and benchmark design."
                    ),
                    "source_type": "web_search",
                    "raw": _verified_raw(query),
                    "published_at": "2026-06-20",
                    "score_hint": 0.77,
                }
            ]

        monkeypatch.setattr(
            "getinfo.intelligence.exploration_loop.PROVIDERS",
            {name: fake_provider for name in ("brave_web", "hn_algolia", "github_repos", "arxiv_api", "openalex")},
        )
        exploration = run_exploration_loop(
            conn,
            run_id="record_specific_reflow_test",
            artifact_dir=tmp_path,
            limit=5,
            max_rounds=1,
            max_results_per_provider=1,
            require_queued=True,
            ai_mode="off",
            generated_by="daily_heavy_record_insight",
        )
        grounding = ensure_source_documents(
            conn,
            run_id="record_specific_reflow_test",
            artifact_dir=tmp_path,
            max_documents=20,
        )
        statuses = {
            row["id"]: row["status"]
            for row in conn.execute("SELECT id, status FROM exploration_tasks ORDER BY id").fetchall()
        }
        documents = conn.execute(
            """
            SELECT COUNT(*)
            FROM source_documents
            WHERE source_url = 'https://example.com/diffusiongemma-transparency-followup'
            """
        ).fetchone()[0]
        chunks = conn.execute(
            """
            SELECT COUNT(*)
            FROM document_chunks dc
            JOIN source_documents sd ON sd.id = dc.document_id
            WHERE sd.source_url = 'https://example.com/diffusiongemma-transparency-followup'
            """
        ).fetchone()[0]
        alias_documents = conn.execute(
            """
            SELECT COUNT(*)
            FROM source_documents
            WHERE normalized_event_id = 'norm_diffusiongemma'
              AND extraction_method = 'markdown_artifact_record_repair_alias'
            """
        ).fetchone()[0]
        alias_chunks = conn.execute(
            """
            SELECT COUNT(*)
            FROM document_chunks dc
            JOIN source_documents sd ON sd.id = dc.document_id
            WHERE sd.normalized_event_id = 'norm_diffusiongemma'
              AND sd.extraction_method = 'markdown_artifact_record_repair_alias'
            """
        ).fetchone()[0]
        conn.execute(
            """
            INSERT INTO topic_evidence
              (id, topic_id, evidence_type, ref_id, source_id, evidence_url, strength,
               layer, privacy_level, observed_at, raw_json)
            VALUES ('topic_evidence_original_record', 'topic_scheduler', 'normalized_event',
                    'norm_diffusiongemma', 'src_deep_research_agent',
                    'https://arxiv.org/abs/2606.20560', 92, 'fact', 'public', ?, '{}')
            ON CONFLICT(topic_id, evidence_type, ref_id) DO NOTHING
            """,
            (utc_now(),),
        )
        for index in range(25):
            raw_id = f"raw_filler_record_{index}"
            norm_id = f"norm_filler_record_{index}"
            filler_url = f"https://example.com/filler-record-{index}"
            conn.execute(
                """
                INSERT INTO raw_events (id, source_id, url, title, fetched_at, provenance_json, raw_json)
                VALUES (?, 'src_filler', ?, ?, ?, '{}', '{}')
                """,
                (raw_id, filler_url, f"Filler high-strength record {index}", utc_now()),
            )
            conn.execute(
                """
                INSERT INTO normalized_events (id, raw_event_id, canonical_url, fingerprint, normalized_json)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    norm_id,
                    raw_id,
                    filler_url,
                    f"fp_filler_record_{index}",
                    json.dumps(
                        {
                            "title": f"Filler high-strength record {index}",
                            "summary": "A higher-strength unrelated item used to prove repaired record evidence is not crowded out.",
                            "priority": "p1",
                        },
                        ensure_ascii=False,
                    ),
                ),
            )
            conn.execute(
                """
                INSERT INTO topic_evidence
                  (id, topic_id, evidence_type, ref_id, source_id, evidence_url, strength,
                   layer, privacy_level, observed_at, raw_json)
                VALUES (?, 'topic_scheduler', 'normalized_event', ?, 'src_filler', ?, 99,
                        'fact', 'public', ?, '{}')
                """,
                (f"topic_evidence_filler_{index}", norm_id, filler_url, utc_now()),
            )
        analysis = run_daily_heavy_analysis(
            conn,
            run_id="record_specific_reflow_test",
            artifact_dir=tmp_path,
            top_clusters=1,
            ai_mode="off",
        )
        artifact_row = conn.execute(
            "SELECT artifact_json FROM analysis_artifacts WHERE topic_id = 'topic_scheduler' LIMIT 1"
        ).fetchone()
        artifact_json = json.loads(artifact_row["artifact_json"]) if artifact_row else {}
        record_insight = artifact_json.get("record_insights", {}).get("norm_diffusiongemma", {})

    assert schedule["queued_count"] == 1
    assert exploration["completed"] == 1
    assert exploration["generated_by"] == "daily_heavy_record_insight"
    assert statuses["task_record_specific"] == "completed"
    assert statuses["task_other_generator"] == "candidate"
    assert grounding["document_count"] >= 1
    assert grounding["chunk_count"] >= 1
    assert documents == 1
    assert chunks >= 1
    assert alias_documents >= 1
    assert alias_chunks >= 1
    assert analysis["analysis_artifact_count"] == 0
    assert analysis["diagnostic_artifact_count"] == 1
    assert record_insight["source_document_reading"]["chunk_count"] >= 1
    assert record_insight["source_document_reading"]["key_claims"]
    assert record_insight["experiment_blueprints"]


def test_report_gate_record_insight_repair_reflows_into_live_refined_record_insight(
    tmp_path: Path, monkeypatch
) -> None:
    _install_successful_exploration_ai(monkeypatch)
    with _conn(tmp_path) as conn:
        conn.execute(
            """
            INSERT INTO sources (id, name, type, platform, status, tier, raw_json)
            VALUES ('src_worldlabs_record', 'World Labs Record', 'research_page', 'web', 'active', 1, '{}')
            ON CONFLICT(id) DO NOTHING
            """
        )
        conn.execute(
            """
            INSERT INTO raw_events (id, source_id, url, title, fetched_at, provenance_json, raw_json)
            VALUES ('raw_world_record', 'src_worldlabs_record', 'https://example.com/world-model-taxonomy',
                    'World model taxonomy article', ?, '{}', '{}')
            """,
            (utc_now(),),
        )
        conn.execute(
            """
            INSERT INTO normalized_events (id, raw_event_id, canonical_url, fingerprint, normalized_json)
            VALUES ('norm_world_record', 'raw_world_record', 'https://example.com/world-model-taxonomy',
                    'fp_world_record', ?)
            """,
            (
                json.dumps(
                    {
                        "title": "World model taxonomy article",
                        "summary": "A record that needs report-gate repair before it can become a formal card.",
                        "topic_ids": ["topic_scheduler"],
                        "source_type": "research_page",
                        "priority": "p0",
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        conn.execute(
            """
            INSERT INTO topic_evidence
              (id, topic_id, evidence_type, ref_id, source_id, evidence_url, strength,
               layer, privacy_level, observed_at, raw_json)
            VALUES ('topic_evidence_world_record', 'topic_scheduler', 'normalized_event',
                    'norm_world_record', 'src_worldlabs_record',
                    'https://example.com/world-model-taxonomy', 96, 'fact', 'public', ?, '{}')
            """,
            (utc_now(),),
        )
        _insert_task(
            conn,
            task_id="task_report_gate_record_repair",
            task_type="record_insight_repair",
            priority="p0",
            query="World model taxonomy article record-specific source reread research question hypotheses experiment blueprint",
            task_json={
                "generated_by": "daily_heavy_record_insight",
                "origin_gate": "report-promotion-gate-v1",
                "source_record_id": "norm_world_record",
                "source_record_title": "World model taxonomy article",
                "source_record_url": "https://example.com/world-model-taxonomy",
                "provider_hints": ["brave_web"],
                "required_evidence": [
                    "matching source chunks for source_record_id",
                    "record-local invention_hypotheses",
                    "record-local experiment_blueprints",
                ],
            },
        )
        schedule = schedule_exploration_backlog(
            conn,
            run_id="report_gate_record_repair_test",
            artifact_dir=tmp_path,
            budget_points=4,
            limit=5,
            execute_private=False,
            generated_by="daily_heavy_record_insight",
        )

        def fake_provider(query: str, *, max_results: int = 5) -> list[dict[str, object]]:
            return [
                {
                    "provider": "brave_web",
                    "title": "World model taxonomy repair evidence",
                    "url": "https://example.com/world-model-taxonomy-repair",
                    "summary": (
                        "Repair evidence explains world-model taxonomy claims, spatial intelligence, "
                        "interactive simulation, benchmark design, reproduction steps, and failure cases."
                    ),
                    "source_type": "web_search",
                    "raw": _verified_raw(query),
                    "published_at": "2026-06-20",
                    "score_hint": 0.82,
                }
            ]

        def fake_quality_checked_agent(**kwargs):
            fallback = dict(kwargs.get("fallback") or {})
            if kwargs.get("agent_id") == "record_research_invention_agent":
                record_payload = {
                    "mechanism_explanation": (
                        "The repaired record is about turning world-model taxonomy from prose into a measurable "
                        "simulation-and-interaction benchmark: define scene state, predict transitions, evaluate "
                        "failure localization, and compare against a non-world-model baseline."
                    ),
                    "research_problem_reframe": {
                        "domain": "world model evaluation",
                        "research_question": "Can taxonomy-grounded source chunks be converted into a benchmark for interactive world-model failure localization?",
                    },
                    "novelty_gap_map": {
                        "gaps": [
                            "Most taxonomy posts do not specify a minimal benchmark with falsification conditions."
                        ],
                        "ignored_variables": [
                            "interactive state coverage",
                            "failure localization",
                            "baseline simulator quality",
                        ],
                    },
                    "method_transfer_candidates": [
                        {
                            "target_domain": "personal research OS",
                            "how_to_try": "Use the taxonomy as a schema for tagging world-model papers, demos, and experiment blueprints.",
                        }
                    ],
                    "invention_hypotheses": [
                        {
                            "title": "Taxonomy-grounded world-model notes can become benchmark specs.",
                            "claim": "If chunks name states, transitions, and failures, a note can compile into a smoke-test benchmark.",
                            "evidence_ids": ["norm_world_record"],
                            "confidence": 0.64,
                        }
                    ],
                    "experiment_blueprints": [
                        {
                            "tier": "smoke_test",
                            "title": "World-model taxonomy to benchmark smoke test",
                            "dataset": "Three taxonomy source chunks plus two baseline simulation tasks.",
                            "minimal_experiment": "Encode one taxonomy category as state/action/failure labels and compare baseline vs world-model evaluator.",
                            "evaluation_metric": "failure localization accuracy and taxonomy coverage",
                            "falsification_criteria": "The labels do not improve failure localization or cannot be reproduced from chunks.",
                        }
                    ],
                    "failure_modes": [
                        {
                            "mode": "taxonomy_without_measurement",
                            "description": "The article may remain conceptual without benchmarkable variables.",
                        }
                    ],
                    "next_exploration_tasks": [],
                    "_ai": {"status": "pass", "provider": "fixture"},
                    "_quality": {
                        "status": "pass",
                        "semantic_status": "pass",
                        "semantic_score": 0.86,
                    },
                }
                records = kwargs["evidence_pack"]["records"]
                return {
                    "record_insights": [
                        {
                            **record_payload,
                            "normalized_event_id": record["record"]["normalized_event_id"],
                        }
                        for record in records
                    ],
                    "_ai": {"status": "pass", "provider": "fixture"},
                    "_quality": {
                        "status": "pass",
                        "semantic_status": "pass",
                        "semantic_score": 0.86,
                    },
                }
            return {
                **fallback,
                "_ai": {"status": "pass", "provider": "fixture"},
                "_quality": {
                    "status": "pass",
                    "semantic_status": "pass",
                    "semantic_score": 0.9,
                },
            }

        monkeypatch.setattr(
            "getinfo.intelligence.exploration_loop.PROVIDERS",
            {name: fake_provider for name in ("brave_web", "hn_algolia", "github_repos", "arxiv_api", "openalex")},
        )
        monkeypatch.setattr("getinfo.intelligence.daily_heavy.run_quality_checked_ai_agent", fake_quality_checked_agent)
        exploration = run_exploration_loop(
            conn,
            run_id="report_gate_record_repair_test",
            artifact_dir=tmp_path,
            limit=3,
            max_rounds=1,
            max_results_per_provider=1,
            require_queued=True,
            ai_mode="off",
            generated_by="daily_heavy_record_insight",
            artifact_slug="report_gate_record_repair",
        )
        grounding = ensure_source_documents(
            conn,
            run_id="report_gate_record_repair_test",
            artifact_dir=tmp_path,
            max_documents=20,
        )
        analysis = run_daily_heavy_analysis(
            conn,
            run_id="report_gate_record_repair_test",
            artifact_dir=tmp_path,
            top_clusters=1,
            ai_mode="dynamic",
        )
        artifact_row = conn.execute(
            "SELECT artifact_json FROM analysis_artifacts WHERE topic_id = 'topic_scheduler' LIMIT 1"
        ).fetchone()
        artifact_json = json.loads(artifact_row["artifact_json"]) if artifact_row else {}
        record_insight = artifact_json.get("record_insights", {}).get("norm_world_record", {})
        alias_chunks = conn.execute(
            """
            SELECT COUNT(*)
            FROM document_chunks dc
            JOIN source_documents sd ON sd.id = dc.document_id
            WHERE sd.normalized_event_id = 'norm_world_record'
              AND sd.extraction_method = 'markdown_artifact_record_repair_alias'
            """
        ).fetchone()[0]

    assert schedule["queued_count"] == 1
    assert exploration["completed"] == 1
    assert grounding["chunk_count"] >= 1
    assert alias_chunks >= 1
    assert analysis["analysis_artifact_count"] == 0
    assert analysis["diagnostic_artifact_count"] == 1
    assert record_insight["source_document_reading"]["chunk_count"] >= 1
    assert record_insight["_generation"]["source"] == "live_ai_record_refinement"
    assert record_insight["experiment_blueprints"][0]["evaluation_metric"] == "failure localization accuracy and taxonomy coverage"


def test_exploration_loop_backfills_expert_corpus_from_queued_tasks(tmp_path: Path, monkeypatch) -> None:
    _install_successful_exploration_ai(monkeypatch)
    with _conn(tmp_path) as conn:
        _insert_task(
            conn,
            task_id="task_expert_backfill",
            task_type="expert_corpus_backfill",
            priority="p0",
            query="Karpathy minimal builder systems papers GitHub talks",
            task_json={
                "generated_by": "expert_corpus.activate",
                "lens_id": "minimal_builder_systems_lens",
                "source_person_id": "person_andrej_karpathy",
                "source_ids": ["src_karpathy_homepage", "src_karpathy_github", "src_karpathy_paper"],
                "source_urls": [
                    "https://karpathy.ai/",
                    "https://github.com/karpathy",
                    "https://arxiv.org/abs/1505.02078",
                ],
                "source_records": [
                    {
                        "id": "src_karpathy_homepage",
                        "url": "https://karpathy.ai/",
                        "type": "personal_homepage",
                        "source_role": "personal_homepage",
                    },
                    {
                        "id": "src_karpathy_github",
                        "url": "https://github.com/karpathy",
                        "type": "github_profile",
                        "source_role": "personal_code_source",
                    },
                    {
                        "id": "src_karpathy_paper",
                        "url": "https://arxiv.org/abs/1505.02078",
                        "type": "paper_index",
                        "source_role": "authored_paper",
                    },
                ],
                "person_identity": {
                    "canonical_name": "Andrej Karpathy",
                    "aliases": ["Karpathy"],
                    "github_handles": ["karpathy"],
                },
                "provider_hints": ["github_repos", "arxiv_api"],
            },
        )
        conn.execute("UPDATE exploration_tasks SET status='queued' WHERE id='task_expert_backfill'")
        conn.commit()

        called: list[str] = []

        def make_provider(provider_name: str):
            def _provider(query: str, *, max_results: int = 5) -> list[dict[str, object]]:
                called.append(provider_name)
                return [
                    {
                        "provider": provider_name,
                        "title": f"{provider_name} evidence for {query}",
                        "url": (
                            "https://github.com/karpathy/autoresearch"
                            if provider_name == "github_repos"
                            else "https://arxiv.org/abs/1505.02078"
                        ),
                        "summary": (
                            "Evidence about minimal systems, agent workflow, implementation, "
                            "benchmarks, and reproducible research loops."
                        ),
                        "source_type": "github_repo" if provider_name == "github_repos" else "paper_index",
                        "raw": _verified_raw(
                            query,
                            provider=provider_name,
                            authors=["Andrej Karpathy"],
                            owner={"login": "karpathy"},
                            readme_text=(
                                "Build a minimal research loop, but the current benchmark has a "
                                "limitation and does not cover distributed training."
                            ),
                        ),
                        "published_at": "2026-06-17",
                        "score_hint": 0.8,
                    }
                ]

            return _provider

        monkeypatch.setattr(
            "getinfo.intelligence.exploration_loop.PROVIDERS",
            {name: make_provider(name) for name in ("brave_web", "hn_algolia", "github_repos", "arxiv_api", "openalex")},
        )
        monkeypatch.setattr(
            "getinfo.intelligence.exploration_loop.fetch_url_text",
            lambda url, **_kwargs: (
                "<main><h1>Verified public work</h1><p>Build a minimal research loop, "
                "compare a baseline, inspect failure traces, and evaluate an ablation. "
                "The method includes a reproducible experiment and explicit limitation.</p></main>"
            ),
        )

        result = run_exploration_loop(
            conn,
            run_id="expert_backfill_test",
            artifact_dir=tmp_path,
            limit=1,
            max_rounds=1,
            max_results_per_provider=1,
            require_queued=True,
            ai_mode="off",
        )
        doc_rows = conn.execute(
            """
                SELECT lens_id, source_person_id, source_id, document_type, trust_tier,
                   text_chunk_ref, raw_json
            FROM expert_corpus_documents
            WHERE raw_json LIKE '%expert_corpus_backfill%'
            ORDER BY id
            """
        ).fetchall()
        sig_rows = conn.execute(
            """
            SELECT lens_id, method_pattern, transfer_pattern
            FROM expert_idea_signatures
            WHERE signature_json LIKE '%expert_corpus_backfill%'
            ORDER BY id
            """
        ).fetchall()
        run_row = conn.execute("SELECT raw_json FROM exploration_runs WHERE task_id='task_expert_backfill'").fetchone()

    assert result["completed"] == 1
    assert "github_repos" in called
    assert "arxiv_api" not in called
    assert "openalex" not in called
    assert len(doc_rows) >= 2
    assert len(sig_rows) >= 2
    assert {row["lens_id"] for row in doc_rows} == {"minimal_builder_systems_lens"}
    assert {row["source_person_id"] for row in doc_rows} == {"person_andrej_karpathy"}
    assert any(row["document_type"] == "code_profile" for row in doc_rows)
    assert any(row["document_type"] == "paper" for row in doc_rows)
    assert any(row["source_id"] == "src_karpathy_paper" for row in doc_rows)
    qualified = [json.loads(row["raw_json"]) for row in doc_rows]
    assert sum(payload["method_evidence_eligible"] is True for payload in qualified) >= 2
    assert all(payload["corpus_role"] == "verified_public_work" for payload in qualified)
    assert all(payload["method_evidence_eligible"] is True for payload in qualified)
    method_payloads = [
        payload for payload in qualified if payload["method_evidence_eligible"] is True
    ]
    assert all(payload["corpus_role"] == "verified_public_work" for payload in method_payloads)
    assert all(float(payload["confidence"]) >= 0.7 for payload in method_payloads)
    assert all(row["text_chunk_ref"] and Path(row["text_chunk_ref"]).exists() for row in doc_rows)
    assert any(payload["negative_evidence"] is True for payload in qualified)
    assert run_row is not None
    raw = json.loads(run_row["raw_json"])
    assert raw["expert_corpus_backfill"]["document_count"] >= 2
    assert raw["expert_corpus_backfill"]["signature_count"] >= 2


def test_expert_corpus_backfill_keeps_person_mismatches_ineligible(tmp_path: Path, monkeypatch) -> None:
    _install_successful_exploration_ai(monkeypatch)
    with _conn(tmp_path) as conn:
        _insert_task(
            conn,
            task_id="task_expert_identity_mismatch",
            task_type="expert_corpus_backfill",
            priority="p0",
            query="Shunyu Yao ReAct agent trajectory papers",
            task_json={
                "generated_by": "expert_corpus.activate",
                "lens_id": "agent_trajectory_react_lens",
                "source_person_id": "person_shunyu_yao",
                "source_ids": ["src_shunyu_yao_homepage"],
                "source_urls": ["https://ysymyth.github.io/"],
                "person_identity": {
                    "canonical_name": "Shunyu Yao",
                    "aliases": [],
                    "github_handles": ["ysymyth"],
                },
                "provider_hints": ["github_repos"],
            },
        )
        conn.execute(
            "UPDATE exploration_tasks SET status='queued' WHERE id='task_expert_identity_mismatch'"
        )
        conn.commit()

        def mismatch_provider(query: str, *, max_results: int = 5) -> list[dict[str, object]]:
            return [
                {
                    "provider": "github_repos",
                    "title": "Unrelated agent framework",
                    "url": "https://github.com/unrelated/example",
                    "summary": "A generic agent repository from a different author.",
                    "source_type": "github_repo",
                    "raw": _verified_raw(
                        query,
                        owner={"login": "unrelated"},
                        authors=["Different Person"],
                    ),
                    "score_hint": 0.8,
                }
            ]

        monkeypatch.setattr(
            "getinfo.intelligence.exploration_loop.PROVIDERS",
            {name: mismatch_provider for name in ("brave_web", "hn_algolia", "github_repos", "arxiv_api", "openalex")},
        )
        result = run_exploration_loop(
            conn,
            run_id="expert_identity_mismatch_test",
            artifact_dir=tmp_path,
            limit=1,
            max_rounds=1,
            max_results_per_provider=1,
            require_queued=True,
            ai_mode="off",
        )
        payloads = [
            json.loads(row[0])
            for row in conn.execute(
                "SELECT raw_json FROM expert_corpus_documents WHERE lens_id='agent_trajectory_react_lens'"
            ).fetchall()
        ]

    assert result["completed"] == 1
    assert payloads
    assert all(payload["method_evidence_eligible"] is False for payload in payloads)
    assert all(payload["corpus_role"] == "probation_unverified_source" for payload in payloads)


def test_exploration_loop_can_target_tasks_by_generated_by(tmp_path: Path, monkeypatch) -> None:
    _install_successful_exploration_ai(monkeypatch)
    with _conn(tmp_path) as conn:
        _insert_task(
            conn,
            task_id="task_expert_target",
            task_type="expert_corpus_backfill",
            priority="p0",
            query="targeted expert corpus",
            task_json={"generated_by": "expert_corpus.activate", "lens_id": "minimal_builder_systems_lens"},
        )
        _insert_task(
            conn,
            task_id="task_other_queued",
            task_type="opportunity_search",
            priority="p0",
            query="other queued task",
            task_json={"generated_by": "source_universe.plan"},
        )
        conn.execute("UPDATE exploration_tasks SET status='queued'")
        conn.commit()

        def fake_provider(query: str, *, max_results: int = 5) -> list[dict[str, object]]:
            return [
                {
                    "provider": "fixture_provider",
                    "title": f"Evidence for {query}",
                    "url": f"https://example.com/{query.replace(' ', '-')}",
                    "summary": "Evidence for targeted execution.",
                    "source_type": "web_search",
                    "raw": _verified_raw(query),
                    "published_at": "2026-06-17",
                    "score_hint": 0.7,
                }
            ]

        monkeypatch.setattr(
            "getinfo.intelligence.exploration_loop.PROVIDERS",
            {name: fake_provider for name in ("brave_web", "hn_algolia", "github_repos", "arxiv_api", "openalex")},
        )
        result = run_exploration_loop(
            conn,
            run_id="generated_by_target_test",
            artifact_dir=tmp_path,
            limit=5,
            max_rounds=1,
            max_results_per_provider=1,
            require_queued=True,
            ai_mode="off",
            generated_by="expert_corpus.activate",
        )
        statuses = {
            row["id"]: row["status"]
            for row in conn.execute("SELECT id, status FROM exploration_tasks ORDER BY id").fetchall()
        }

    assert result["completed"] == 1
    assert result["inspected"] == 1
    assert result["generated_by"] == "expert_corpus.activate"
    assert statuses["task_expert_target"] == "completed"
    assert statuses["task_other_queued"] == "queued"
