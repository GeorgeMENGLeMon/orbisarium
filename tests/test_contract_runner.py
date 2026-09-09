from __future__ import annotations

import json
import hashlib
import os
import sqlite3
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from getinfo.pipeline.contract_runner import (
    _append_step_completed,
    _latest_analysis_topic_ids,
    _record_collector_results,
    run_contract,
)
from getinfo.pipeline.preflight import PreflightError
from getinfo.runtime.context import RuntimeContext
from getinfo.sources.dispatcher import (
    DispatchBatch,
    DispatchBudget,
    SourceDispatchItem,
)
from getinfo.storage.sqlite_capsule import init_sqlite
from getinfo.utils import read_jsonl


def test_step_trace_uses_compact_receipt_and_preserves_full_result(tmp_path: Path) -> None:
    artifact_dir = tmp_path / "run"
    trace_path = artifact_dir / "trace.jsonl"
    result = {
        "status": "pass",
        "candidate_count": 500,
        "candidate_ids": [f"cand_{index:04d}" for index in range(500)],
        "nested": {"scores": [{"id": index, "score": 80.0} for index in range(250)]},
    }

    _append_step_completed(
        trace_path=trace_path,
        artifact_dir=artifact_dir,
        step_id="build candidates/unsafe name",
        result=result,
    )

    event = read_jsonl(trace_path)[0]
    receipt = event["result"]
    assert receipt["candidate_count"] == 500
    assert receipt["candidate_ids"]["count"] == 500
    assert receipt["candidate_ids"]["truncated"] is True
    assert receipt["nested"]["scores"]["count"] == 250
    assert len(trace_path.read_bytes()) < 20_000

    detail_path = artifact_dir / receipt["_detail_artifact"]
    assert detail_path.name == "build-candidates-unsafe-name.json"
    assert json.loads(detail_path.read_text(encoding="utf-8")) == result
    assert receipt["_detail_bytes"] == detail_path.stat().st_size
    assert len(receipt["_detail_sha256"]) == 64


def test_latest_analysis_topic_ids_ignore_running_and_non_daily_analysis(tmp_path: Path) -> None:
    db_path = tmp_path / "runtime.sqlite"
    init_sqlite(db_path)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO analysis_runs
              (id, run_id, contract_id, status, selected_topics_json, started_at, finished_at, raw_json)
            VALUES ('analysis_old', 'analysis-topic-run', 'daily-heavy-intelligence', 'completed',
                    '["topic_old"]', '2026-01-01T00:00:00Z', '2026-01-01T00:01:00Z', '{}')
            """
        )
        conn.execute(
            """
            INSERT INTO analysis_runs
              (id, run_id, contract_id, status, selected_topics_json, started_at, finished_at, raw_json)
            VALUES ('analysis_new', 'analysis-topic-run', 'daily-heavy-intelligence', 'running',
                    '["topic_b", "topic_a", "topic_b"]', '2026-01-02T00:00:00Z', NULL, '{}')
            """
        )
        conn.execute(
            """
            INSERT INTO analysis_runs
              (id, run_id, contract_id, status, selected_topics_json, started_at, finished_at, raw_json)
            VALUES ('analysis_invention', 'analysis-topic-run', 'research-invention', 'completed',
                    '["topic_wrong"]', '2026-01-03T00:00:00Z', '2026-01-03T00:01:00Z', '{}')
            """
        )
        conn.commit()

        assert _latest_analysis_topic_ids(conn, run_id="analysis-topic-run") == (
            "topic_old",
        )


def test_collector_health_recorder_understands_healthy_source_statuses(tmp_path: Path) -> None:
    db_path = tmp_path / "runtime.sqlite"
    init_sqlite(db_path)
    with sqlite3.connect(db_path) as conn:
        for source_id in ("src_new", "src_unchanged", "src_failed"):
            conn.execute(
                """
                INSERT INTO sources
                  (id, name, type, platform, status, tier, collector, raw_json)
                VALUES (?, ?, 'official_blog', 'web', 'candidate', 1, 'source_coverage', '{}')
                """,
                (source_id, source_id),
            )
            conn.execute(
                "INSERT INTO source_health (source_id, updated_at) VALUES (?, '2026-08-09T00:00:00Z')",
                (source_id,),
            )
        conn.commit()

        _record_collector_results(
            conn,
            "health-status-run",
            {
                "sources": [
                    {"source_id": "src_new", "status": "healthy_new"},
                    {"source_id": "src_unchanged", "health_status": "healthy_unchanged"},
                    {"source_id": "src_failed", "status": "failed_transport_or_capture"},
                ]
            },
        )
        rows = {
            row[0]: row[1:]
            for row in conn.execute(
                """
                SELECT source_id, success_count, failure_count, last_status
                FROM source_health
                WHERE source_id IN ('src_new', 'src_unchanged', 'src_failed')
                """
            ).fetchall()
        }

    assert rows["src_new"] == (1, 0, "pass")
    assert rows["src_unchanged"] == (1, 0, "pass")
    assert rows["src_failed"] == (0, 1, "fail")


def test_contract_runner_dispatches_dossier_studyos_export(
    tmp_path: Path,
    monkeypatch,
) -> None:
    project = tmp_path / "repo"
    draft_root = tmp_path / "studyos-drafts"
    contract_path = _write_minimal_contract_project(
        project,
        contract={
            "id": "dossier_studyos_export",
            "preflight": {
                "require_writable_artifacts": True,
                "forbid_enabled_providers": [],
            },
            "steps": [
                {
                    "id": "export_dossiers",
                    "type": "studyos.export_dossiers",
                    "dossier_ids": ["dossier_one", "dossier_two"],
                    "draft_root": str(draft_root),
                    "limit": 3,
                }
            ],
        },
    )
    calls: list[dict[str, object]] = []

    def fake_export(
        conn,
        *,
        run_id: str,
        artifact_dir: Path,
        dossier_ids: tuple[str, ...] | None,
        draft_root: str | Path | None,
        limit: int,
        dry_run: bool,
    ) -> dict[str, object]:
        calls.append(
            {
                "run_id": run_id,
                "artifact_dir": artifact_dir,
                "dossier_ids": dossier_ids,
                "draft_root": draft_root,
                "limit": limit,
                "dry_run": dry_run,
            }
        )
        return {"status": "pass", "exported_count": 2}

    monkeypatch.setattr(
        "getinfo.pipeline.contract_runner.export_dossiers_to_studyos",
        fake_export,
    )

    result = run_contract(
        contract_path,
        project_root=project,
        dry_run=True,
        run_id="dossier_studyos_export_run",
    )

    assert result["status"] == "passed"
    assert len(calls) == 1
    assert calls[0]["run_id"] == "dossier_studyos_export_run"
    assert calls[0]["dossier_ids"] == ("dossier_one", "dossier_two")
    assert calls[0]["draft_root"] == str(draft_root)
    assert calls[0]["limit"] == 3
    assert calls[0]["dry_run"] is True
    assert Path(calls[0]["artifact_dir"]).name == "dossier_studyos_export_run"


def test_contract_runner_dispatches_zotero_dossier_export(
    tmp_path: Path,
    monkeypatch,
) -> None:
    project = tmp_path / "repo"
    import_root = tmp_path / "zotero-import"
    contract_path = _write_minimal_contract_project(
        project,
        contract={
            "id": "zotero_dossier_export",
            "preflight": {
                "require_writable_artifacts": True,
                "forbid_enabled_providers": [],
            },
            "steps": [
                {
                    "id": "export_zotero",
                    "type": "zotero.export_dossier_papers",
                    "dossier_ids": ["dossier_one"],
                    "import_root": str(import_root),
                    "limit": 4,
                }
            ],
        },
    )
    calls: list[dict[str, object]] = []

    def fake_export(
        conn,
        *,
        run_id: str,
        artifact_dir: Path,
        dossier_ids: tuple[str, ...] | None,
        import_root: str | Path | None,
        limit: int,
        dry_run: bool,
    ) -> dict[str, object]:
        calls.append(
            {
                "run_id": run_id,
                "artifact_dir": artifact_dir,
                "dossier_ids": dossier_ids,
                "import_root": import_root,
                "limit": limit,
                "dry_run": dry_run,
            }
        )
        return {"status": "pass", "publication_count": 1}

    monkeypatch.setattr(
        "getinfo.pipeline.contract_runner.export_dossier_papers_to_zotero",
        fake_export,
    )

    result = run_contract(
        contract_path,
        project_root=project,
        dry_run=True,
        run_id="zotero_dossier_export_run",
    )

    assert result["status"] == "passed"
    assert calls[0]["dossier_ids"] == ("dossier_one",)
    assert calls[0]["import_root"] == str(import_root)
    assert calls[0]["limit"] == 4
    assert calls[0]["dry_run"] is True


def test_contract_runner_dispatches_opportunity_event_expansion(
    tmp_path: Path,
    monkeypatch,
) -> None:
    project = tmp_path / "repo"
    contract_path = _write_minimal_contract_project(
        project,
        contract={
            "id": "opportunity_event_expansion",
            "preflight": {
                "require_writable_artifacts": True,
                "forbid_enabled_providers": [],
            },
            "steps": [
                {
                    "id": "expand_opportunities",
                    "type": "opportunity_events.expand",
                    "profile_path": "config/personal-opportunity-profile.yaml",
                    "ai_mode": "dynamic",
                    "limit": 12,
                }
            ],
        },
    )
    calls: list[dict[str, object]] = []

    def fake_expand(
        conn,
        *,
        run_id: str,
        artifact_dir: Path,
        profile_path: Path,
        ai_mode: str,
        limit: int,
        due_only: bool,
    ) -> dict[str, object]:
        calls.append(
            {
                "run_id": run_id,
                "artifact_dir": artifact_dir,
                "profile_path": profile_path,
                "ai_mode": ai_mode,
                "limit": limit,
                "due_only": due_only,
            }
        )
        return {"status": "pass", "event_count": 2}

    monkeypatch.setattr(
        "getinfo.pipeline.contract_runner.expand_opportunity_events",
        fake_expand,
    )

    result = run_contract(
        contract_path,
        project_root=project,
        dry_run=False,
        run_id="opportunity_event_expansion_run",
    )

    assert result["status"] == "passed"
    assert calls == [
        {
            "run_id": "opportunity_event_expansion_run",
            "artifact_dir": calls[0]["artifact_dir"],
            "profile_path": project / "config/personal-opportunity-profile.yaml",
            "ai_mode": "dynamic",
            "limit": 12,
            "due_only": False,
        }
    ]


def test_contract_runner_dispatches_opportunity_quality_gate(
    tmp_path: Path,
    monkeypatch,
) -> None:
    project = tmp_path / "repo"
    contract_path = _write_minimal_contract_project(
        project,
        contract={
            "id": "opportunity_quality",
            "preflight": {
                "require_writable_artifacts": True,
                "forbid_enabled_providers": [],
            },
            "steps": [
                {
                    "id": "audit_opportunities",
                    "type": "opportunity_events.quality_gate",
                    "min_verified_events": 1,
                }
            ],
        },
    )
    calls: list[dict[str, object]] = []

    def fake_audit(
        conn,
        *,
        run_id: str,
        artifact_dir: Path,
        min_verified_events: int,
    ) -> dict[str, object]:
        calls.append(
            {
                "run_id": run_id,
                "artifact_dir": artifact_dir,
                "min_verified_events": min_verified_events,
            }
        )
        return {"status": "pass", "event_count": 1}

    monkeypatch.setattr(
        "getinfo.pipeline.contract_runner.audit_opportunity_events",
        fake_audit,
    )

    result = run_contract(
        contract_path,
        project_root=project,
        dry_run=False,
        run_id="opportunity_quality_run",
    )

    assert result["status"] == "passed"
    assert calls == [
        {
            "run_id": "opportunity_quality_run",
            "artifact_dir": calls[0]["artifact_dir"],
            "min_verified_events": 1,
        }
    ]


def _write_minimal_contract_project(
    project: Path,
    *,
    contract: dict[str, object],
) -> Path:
    (project / "config").mkdir(parents=True)
    (project / "contracts").mkdir()
    (project / "config/models.yaml").write_text(json.dumps({"providers": {}}), encoding="utf-8")
    (project / "config/sources-registry.yaml").write_text(json.dumps({"sources": []}), encoding="utf-8")
    (project / "config/people-registry.yaml").write_text(json.dumps({"people": []}), encoding="utf-8")
    contract_path = project / "contracts/resumable.yaml"
    contract_path.write_text(json.dumps(contract), encoding="utf-8")
    return contract_path


def test_contract_runner_hands_claimed_sources_to_collector_and_records_outcomes(
    tmp_path: Path,
    monkeypatch,
) -> None:
    project = tmp_path / "repo"
    contract_path = _write_minimal_contract_project(
        project,
        contract={
            "id": "adaptive_source_dispatch",
            "preflight": {"require_writable_artifacts": True, "forbid_enabled_providers": []},
            "steps": [
                {
                    "id": "claim_due_public",
                    "type": "source_dispatch.claim_due",
                    "source_types": ["official_blog"],
                    "max_sources": 4,
                    "max_requests": 8,
                },
                {
                    "id": "scan_due_public",
                    "type": "collector.source_coverage",
                    "dispatch_from": "claim_due_public",
                    "limit_per_source": 2,
                },
            ],
        },
    )
    calls: dict[str, object] = {}
    batch = DispatchBatch(
        id="batch_fixture",
        status="pass",
        run_id="adaptive_dispatch_run",
        step_id="claim_due_public",
        claimed_at="2026-08-09T00:00:00+00:00",
        lease_expires_at="2026-08-09T00:15:00+00:00",
        items=(
            SourceDispatchItem(
                source_id="src_due",
                canonical_url="https://example.com/news",
                host="example.com",
                source_type="official_blog",
                expected_requests=1,
                expected_wall_ms=1000,
                expected_bytes=0,
                next_due_at="2026-08-08T00:00:00+00:00",
            ),
        ),
        budget=DispatchBudget(max_sources=4, max_requests=8),
    )

    monkeypatch.setattr(
        "getinfo.pipeline.contract_runner.AdaptiveSourceDispatcher.claim_due",
        lambda self, **kwargs: batch,
    )

    def fake_collect(conn, **kwargs):
        calls["source_ids"] = kwargs["source_ids"]
        calls["source_types"] = kwargs["source_types"]
        return {
            "status": "pass",
            "source_count": 1,
            "sources": [
                {
                    "source_id": "src_due",
                    "health_status": "healthy_updated",
                    "attempted_capture_count": 1,
                    "updated_document_count": 1,
                    "new_document_count": 0,
                    "unchanged_document_count": 0,
                }
            ],
        }

    def fake_complete(self, *, batch_id, outcomes, now):
        calls["batch_id"] = batch_id
        calls["outcomes"] = outcomes
        return {"status": "pass", "completed_count": len(outcomes)}

    monkeypatch.setattr("getinfo.pipeline.contract_runner.collect_source_coverage", fake_collect)
    monkeypatch.setattr(
        "getinfo.pipeline.contract_runner.AdaptiveSourceDispatcher.complete",
        fake_complete,
    )

    result = run_contract(
        contract_path,
        project_root=project,
        dry_run=True,
        run_id="adaptive_dispatch_run",
    )

    assert result["status"] == "passed"
    assert calls["source_ids"] == ("src_due",)
    assert calls["source_types"] == ()
    assert calls["batch_id"] == "batch_fixture"
    assert calls["outcomes"][0].source_id == "src_due"
    assert calls["outcomes"][0].updated_document_count == 1


def test_contract_runner_does_not_broad_scan_when_dispatch_batch_is_empty(
    tmp_path: Path,
    monkeypatch,
) -> None:
    project = tmp_path / "repo"
    contract_path = _write_minimal_contract_project(
        project,
        contract={
            "id": "adaptive_source_dispatch_empty",
            "preflight": {"require_writable_artifacts": True, "forbid_enabled_providers": []},
            "steps": [
                {"id": "claim_due_public", "type": "source_dispatch.claim_due"},
                {
                    "id": "scan_due_public",
                    "type": "collector.source_coverage",
                    "dispatch_from": "claim_due_public",
                },
            ],
        },
    )
    empty = DispatchBatch(
        id="batch_empty",
        status="no_due_sources",
        run_id="adaptive_dispatch_empty_run",
        step_id="claim_due_public",
        claimed_at="2026-08-09T00:00:00+00:00",
        lease_expires_at="2026-08-09T00:15:00+00:00",
        items=(),
        budget=DispatchBudget(),
    )
    monkeypatch.setattr(
        "getinfo.pipeline.contract_runner.AdaptiveSourceDispatcher.claim_due",
        lambda self, **kwargs: empty,
    )
    monkeypatch.setattr(
        "getinfo.pipeline.contract_runner.collect_source_coverage",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("empty dispatch must not invoke a broad collector scan")
        ),
    )

    result = run_contract(
        contract_path,
        project_root=project,
        dry_run=True,
        run_id="adaptive_dispatch_empty_run",
    )
    trace = read_jsonl(Path(result["artifact_dir"]) / "trace.jsonl")

    assert result["status"] == "passed"
    completed = next(
        event
        for event in trace
        if event.get("event") == "step.completed" and event.get("step_id") == "scan_due_public"
    )
    assert completed["result"]["status"] == "no_due_sources"


def test_contract_runner_source_coverage_sweep_reuses_one_capsule_until_no_sources_are_due(
    tmp_path: Path,
    monkeypatch,
) -> None:
    project = tmp_path / "repo"
    contract_path = _write_minimal_contract_project(
        project,
        contract={
            "id": "adaptive_source_dispatch_sweep",
            "preflight": {"require_writable_artifacts": True, "forbid_enabled_providers": []},
            "steps": [
                {
                    "id": "sweep_due_public",
                    "type": "source_dispatch.coverage_sweep",
                    "source_types": ["official_blog"],
                    "max_batches": 5,
                    "max_sources": 1,
                    "limit_per_source": 2,
                }
            ],
        },
    )
    batches = iter(
        [
            DispatchBatch(
                id="batch_one",
                status="pass",
                run_id="adaptive_dispatch_sweep_run",
                step_id="sweep_due_public.batch_01",
                claimed_at="2026-08-09T00:00:00+00:00",
                lease_expires_at="2026-08-09T00:15:00+00:00",
                items=(
                    SourceDispatchItem(
                        source_id="src_one",
                        canonical_url="https://one.example/news",
                        host="one.example",
                        source_type="official_blog",
                        expected_requests=1,
                        expected_wall_ms=1000,
                        expected_bytes=0,
                        next_due_at="2026-08-08T00:00:00+00:00",
                    ),
                ),
                budget=DispatchBudget(max_sources=1),
            ),
            DispatchBatch(
                id="batch_two",
                status="pass",
                run_id="adaptive_dispatch_sweep_run",
                step_id="sweep_due_public.batch_02",
                claimed_at="2026-08-09T00:01:00+00:00",
                lease_expires_at="2026-08-09T00:16:00+00:00",
                items=(
                    SourceDispatchItem(
                        source_id="src_two",
                        canonical_url="https://two.example/news",
                        host="two.example",
                        source_type="official_blog",
                        expected_requests=1,
                        expected_wall_ms=1000,
                        expected_bytes=0,
                        next_due_at="2026-08-08T00:00:00+00:00",
                    ),
                ),
                budget=DispatchBudget(max_sources=1),
            ),
            DispatchBatch(
                id="batch_empty",
                status="no_due_sources",
                run_id="adaptive_dispatch_sweep_run",
                step_id="sweep_due_public.batch_03",
                claimed_at="2026-08-09T00:02:00+00:00",
                lease_expires_at="2026-08-09T00:17:00+00:00",
                items=(),
                budget=DispatchBudget(max_sources=1),
            ),
        ]
    )
    claim_step_ids: list[str] = []
    collected_source_ids: list[tuple[str, ...]] = []
    completed_batch_ids: list[str] = []

    def fake_claim(self, **kwargs):
        claim_step_ids.append(kwargs["step_id"])
        return next(batches)

    def fake_collect(conn, **kwargs):
        source_ids = kwargs["source_ids"]
        collected_source_ids.append(source_ids)
        source_id = source_ids[0]
        is_first = source_id == "src_one"
        return {
            "status": "pass",
            "source_count": 1,
            "source_type_count": 1,
            "event_count": 1,
            "event_source_count": 1,
            "failed_source_count": 0,
            "capture_receipt_count": 1,
            "successful_capture_receipt_count": 1,
            "failed_capture_receipt_count": 0,
            "skipped_capture_receipt_count": 0,
            "duplicate_capture_receipt_count": 0,
            "discovered_count": 1,
            "attempted_capture_count": 1,
            "rejected_count": 0,
            "new_document_count": 1 if is_first else 0,
            "updated_document_count": 0 if is_first else 1,
            "unchanged_document_count": 0,
            "full_capture_ok_count": 1,
            "normalized_events_created": 1,
            "sources": [
                {
                    "source_id": source_id,
                    "health_status": "healthy_new" if is_first else "healthy_updated",
                    "attempted_capture_count": 1,
                    "new_document_count": 1 if is_first else 0,
                    "updated_document_count": 0 if is_first else 1,
                    "unchanged_document_count": 0,
                }
            ],
        }

    def fake_complete(self, *, batch_id, outcomes, now):
        completed_batch_ids.append(batch_id)
        return {"status": "pass", "completed_count": len(outcomes), "failure_count": 0}

    monkeypatch.setattr(
        "getinfo.pipeline.contract_runner.AdaptiveSourceDispatcher.claim_due",
        fake_claim,
    )
    monkeypatch.setattr("getinfo.pipeline.contract_runner.collect_source_coverage", fake_collect)
    monkeypatch.setattr(
        "getinfo.pipeline.contract_runner.AdaptiveSourceDispatcher.complete",
        fake_complete,
    )

    result = run_contract(
        contract_path,
        project_root=project,
        dry_run=True,
        run_id="adaptive_dispatch_sweep_run",
    )
    artifact_dir = Path(result["artifact_dir"])
    summary = json.loads((artifact_dir / "source-coverage.json").read_text(encoding="utf-8"))

    assert result["status"] == "passed"
    assert claim_step_ids == [
        "sweep_due_public.batch_01",
        "sweep_due_public.batch_02",
        "sweep_due_public.batch_03",
    ]
    assert collected_source_ids == [("src_one",), ("src_two",)]
    assert completed_batch_ids == ["batch_one", "batch_two"]
    assert summary["status"] == "pass"
    assert summary["batch_count"] == 2
    assert summary["claim_count"] == 3
    assert summary["source_count"] == 2
    assert summary["new_document_count"] == 1
    assert summary["updated_document_count"] == 1
    assert summary["stopped_reason"] == "no_due_sources"


def test_contract_runner_resumes_from_first_incomplete_step(tmp_path: Path, monkeypatch) -> None:
    project = tmp_path / "repo"
    contract_path = _write_minimal_contract_project(
        project,
        contract={
            "id": "resumable_contract",
            "preflight": {"require_writable_artifacts": True, "forbid_enabled_providers": []},
            "steps": [
                {"id": "collect_people", "type": "collector.people_graph"},
                {"id": "collect_market", "type": "collector.market_data"},
            ],
        },
    )
    calls = {"people": 0, "market": 0}

    def fake_people(conn, *, artifact_dir: Path, dry_run: bool) -> dict[str, object]:
        calls["people"] += 1
        return {"status": "pass", "people": 1}

    def fake_market(conn, *, artifact_dir: Path, config_path: Path, dry_run: bool) -> dict[str, object]:
        calls["market"] += 1
        if calls["market"] == 1:
            raise RuntimeError("simulated interruption")
        return {"status": "pass", "events": 1}

    monkeypatch.setattr("getinfo.pipeline.contract_runner.collect_people_graph", fake_people)
    monkeypatch.setattr("getinfo.pipeline.contract_runner.collect_market_data", fake_market)

    first = run_contract(contract_path, project_root=project, dry_run=True, run_id="resume_run")
    second = run_contract(contract_path, project_root=project, dry_run=True, run_id="resume_run")
    trace = read_jsonl(Path(second["artifact_dir"]) / "trace.jsonl")

    assert first["status"] == "failed"
    assert second["status"] == "passed"
    assert calls == {"people": 1, "market": 2}
    assert any(
        event.get("event") == "step.resumed"
        and event.get("step_id") == "collect_people"
        for event in trace
    )


def test_contract_runner_explicit_resume_accepts_verified_prior_receipts_after_code_change(
    tmp_path: Path,
    monkeypatch,
) -> None:
    project = tmp_path / "repo"
    contract = {
        "id": "explicit_resume",
        "preflight": {"require_writable_artifacts": True, "forbid_enabled_providers": []},
        "steps": [
            {"id": "collect_people", "type": "collector.people_graph"},
            {"id": "collect_market", "type": "collector.market_data"},
        ],
    }
    contract_path = _write_minimal_contract_project(project, contract=contract)
    calls = {"people": 0, "market": 0}

    def fake_people(conn, *, artifact_dir: Path, dry_run: bool) -> dict[str, object]:
        calls["people"] += 1
        return {"status": "pass", "people": 1}

    def fake_market(conn, *, artifact_dir: Path, config_path: Path, dry_run: bool) -> dict[str, object]:
        calls["market"] += 1
        if calls["market"] == 1:
            raise RuntimeError("simulated interruption")
        return {"status": "pass", "events": 1}

    monkeypatch.setattr("getinfo.pipeline.contract_runner.collect_people_graph", fake_people)
    monkeypatch.setattr("getinfo.pipeline.contract_runner.collect_market_data", fake_market)

    first = run_contract(contract_path, project_root=project, dry_run=True, run_id="explicit_resume_run")
    contract["revision"] = 2
    contract_path.write_text(json.dumps(contract), encoding="utf-8")
    second = run_contract(
        contract_path,
        project_root=project,
        dry_run=True,
        run_id="explicit_resume_run",
        resume_from_step=1,
    )
    trace = read_jsonl(Path(second["artifact_dir"]) / "trace.jsonl")

    assert first["status"] == "failed"
    assert second["status"] == "passed"
    assert calls == {"people": 1, "market": 2}
    assert any(
        event.get("event") == "step.resumed_explicit"
        and event.get("step_id") == "collect_people"
        and event.get("step_index") == 0
        for event in trace
    )


def test_contract_runner_explicit_resume_rechecks_current_quality_gates(
    tmp_path: Path,
    monkeypatch,
) -> None:
    project = tmp_path / "repo"
    contract = {
        "id": "explicit_resume_quality_gate",
        "preflight": {"require_writable_artifacts": True, "forbid_enabled_providers": []},
        "steps": [
            {"id": "collect_people", "type": "collector.people_graph"},
            {"id": "collect_market", "type": "collector.market_data"},
        ],
    }
    contract_path = _write_minimal_contract_project(project, contract=contract)
    calls = {"people": 0, "market": 0}

    def fake_people(conn, *, artifact_dir: Path, dry_run: bool) -> dict[str, object]:
        calls["people"] += 1
        return {"status": "pass", "people": 1}

    def fake_market(conn, *, artifact_dir: Path, config_path: Path, dry_run: bool) -> dict[str, object]:
        calls["market"] += 1
        raise RuntimeError("simulated interruption")

    monkeypatch.setattr("getinfo.pipeline.contract_runner.collect_people_graph", fake_people)
    monkeypatch.setattr("getinfo.pipeline.contract_runner.collect_market_data", fake_market)

    first = run_contract(contract_path, project_root=project, dry_run=True, run_id="quality_gate_run")
    contract["revision"] = 2
    contract["steps"][0]["required_result_statuses"] = ["pass"]
    contract["steps"][0]["required_result_minimums"] = {"people": 2}
    contract_path.write_text(json.dumps(contract), encoding="utf-8")
    second = run_contract(
        contract_path,
        project_root=project,
        dry_run=True,
        run_id="quality_gate_run",
        resume_from_step=1,
    )
    trace = read_jsonl(Path(second["artifact_dir"]) / "trace.jsonl")

    assert first["status"] == "failed"
    assert second["status"] == "failed_resume_checkpoint"
    assert calls == {"people": 1, "market": 1}
    assert any(
        event.get("event") == "step.resume_checkpoint_invalid"
        and event.get("step_id") == "collect_people"
        and event.get("reason") == "receipt_result_not_resumable_under_current_contract"
        for event in trace
    )


def test_contract_runner_explicit_resume_rejects_missing_declared_output_file(
    tmp_path: Path,
    monkeypatch,
) -> None:
    project = tmp_path / "repo"
    export_path = tmp_path / "studyos" / "dossier.md"
    contract = {
        "id": "explicit_resume_output_integrity",
        "preflight": {"require_writable_artifacts": True, "forbid_enabled_providers": []},
        "steps": [
            {"id": "export_dossier", "type": "studyos.export_dossiers"},
            {"id": "collect_market", "type": "collector.market_data"},
        ],
    }
    contract_path = _write_minimal_contract_project(project, contract=contract)
    calls = {"export": 0, "market": 0}

    def fake_export(
        conn,
        *,
        run_id: str,
        artifact_dir: Path,
        dossier_ids: tuple[str, ...] | None,
        draft_root: str | Path | None,
        limit: int,
        dry_run: bool,
    ) -> dict[str, object]:
        calls["export"] += 1
        export_path.parent.mkdir(parents=True, exist_ok=True)
        payload = b"verified dossier\n"
        export_path.write_bytes(payload)
        return {
            "status": "pass",
            "exported_count": 1,
            "exported": [{"status": "exported", "target_path": str(export_path)}],
            "output_files": [
                {
                    "path": str(export_path),
                    "sha256": hashlib.sha256(payload).hexdigest(),
                    "size_bytes": len(payload),
                }
            ],
        }

    def fake_market(conn, *, artifact_dir: Path, config_path: Path, dry_run: bool) -> dict[str, object]:
        calls["market"] += 1
        raise RuntimeError("simulated interruption")

    monkeypatch.setattr(
        "getinfo.pipeline.contract_runner.export_dossiers_to_studyos",
        fake_export,
    )
    monkeypatch.setattr("getinfo.pipeline.contract_runner.collect_market_data", fake_market)

    first = run_contract(
        contract_path,
        project_root=project,
        dry_run=False,
        run_id="output_integrity_run",
    )
    export_path.unlink()
    second = run_contract(
        contract_path,
        project_root=project,
        dry_run=False,
        run_id="output_integrity_run",
        resume_from_step=1,
    )
    trace = read_jsonl(Path(second["artifact_dir"]) / "trace.jsonl")

    assert first["status"] == "failed"
    assert second["status"] == "failed_resume_checkpoint"
    assert calls == {"export": 1, "market": 1}
    assert any(
        event.get("event") == "step.resume_checkpoint_invalid"
        and event.get("step_id") == "export_dossier"
        and event.get("reason") == "receipt_output_file_missing"
        for event in trace
    )


def test_contract_runner_explicit_resume_rejects_trace_verified_blocked_result(
    tmp_path: Path,
    monkeypatch,
) -> None:
    project = tmp_path / "repo"
    contract = {
        "id": "explicit_trace_resume",
        "preflight": {"require_writable_artifacts": True, "forbid_enabled_providers": []},
        "steps": [
            {"id": "collect_people", "type": "collector.people_graph"},
            {"id": "collect_market", "type": "collector.market_data"},
        ],
    }
    contract_path = _write_minimal_contract_project(project, contract=contract)
    calls = {"people": 0, "market": 0}

    def fake_people(conn, *, artifact_dir: Path, dry_run: bool) -> dict[str, object]:
        calls["people"] += 1
        return {"status": "blocked", "reason": "evidence pending"}

    def fake_market(conn, *, artifact_dir: Path, config_path: Path, dry_run: bool) -> dict[str, object]:
        calls["market"] += 1
        if calls["market"] == 1:
            raise RuntimeError("simulated interruption")
        return {"status": "pass", "events": 1}

    monkeypatch.setattr("getinfo.pipeline.contract_runner.collect_people_graph", fake_people)
    monkeypatch.setattr("getinfo.pipeline.contract_runner.collect_market_data", fake_market)

    first = run_contract(contract_path, project_root=project, dry_run=True, run_id="trace_resume_run")
    contract["revision"] = 2
    contract_path.write_text(json.dumps(contract), encoding="utf-8")
    second = run_contract(
        contract_path,
        project_root=project,
        dry_run=True,
        run_id="trace_resume_run",
        resume_from_step=1,
    )
    trace = read_jsonl(Path(second["artifact_dir"]) / "trace.jsonl")

    assert first["status"] == "failed"
    assert second["status"] == "failed_resume_checkpoint"
    assert calls == {"people": 1, "market": 1}
    assert any(
        event.get("event") == "step.resume_checkpoint_invalid"
        and event.get("step_id") == "collect_people"
        and event.get("reason") == "trace_result_not_resumable"
        for event in trace
    )


def test_contract_runner_explicit_resume_accepts_declared_blocked_receipt(
    tmp_path: Path,
    monkeypatch,
) -> None:
    project = tmp_path / "repo"
    contract = {
        "id": "explicit_blocked_receipt_resume",
        "preflight": {"require_writable_artifacts": True, "forbid_enabled_providers": []},
        "steps": [
            {
                "id": "collect_people",
                "type": "collector.people_graph",
                "resumable_result_statuses": ["blocked"],
            },
            {"id": "collect_market", "type": "collector.market_data"},
        ],
    }
    contract_path = _write_minimal_contract_project(project, contract=contract)
    calls = {"people": 0, "market": 0}

    def fake_people(conn, *, artifact_dir: Path, dry_run: bool) -> dict[str, object]:
        calls["people"] += 1
        return {"status": "blocked", "reason": "evidence pending"}

    def fake_market(conn, *, artifact_dir: Path, config_path: Path, dry_run: bool) -> dict[str, object]:
        calls["market"] += 1
        if calls["market"] == 1:
            raise RuntimeError("simulated interruption")
        return {"status": "pass", "events": 1}

    monkeypatch.setattr("getinfo.pipeline.contract_runner.collect_people_graph", fake_people)
    monkeypatch.setattr("getinfo.pipeline.contract_runner.collect_market_data", fake_market)

    first = run_contract(
        contract_path,
        project_root=project,
        dry_run=True,
        run_id="blocked_receipt_resume_run",
    )
    receipt_path = (
        Path(first["artifact_dir"])
        / "step-receipts"
        / "000-collect_people.json"
    )
    contract["revision"] = 2
    contract_path.write_text(json.dumps(contract), encoding="utf-8")
    second = run_contract(
        contract_path,
        project_root=project,
        dry_run=True,
        run_id="blocked_receipt_resume_run",
        resume_from_step=1,
    )
    trace = read_jsonl(Path(second["artifact_dir"]) / "trace.jsonl")

    assert first["status"] == "failed"
    assert receipt_path.exists()
    assert second["status"] == "passed"
    assert calls == {"people": 1, "market": 2}
    assert any(
        event.get("event") == "step.resumed_explicit"
        and event.get("step_id") == "collect_people"
        and event.get("verification_source") == "receipt"
        for event in trace
    )


def test_contract_runner_explicit_resume_accepts_declared_blocked_trace_result(
    tmp_path: Path,
    monkeypatch,
) -> None:
    project = tmp_path / "repo"
    contract = {
        "id": "explicit_blocked_trace_resume",
        "preflight": {"require_writable_artifacts": True, "forbid_enabled_providers": []},
        "steps": [
            {"id": "collect_people", "type": "collector.people_graph"},
            {"id": "collect_market", "type": "collector.market_data"},
        ],
    }
    contract_path = _write_minimal_contract_project(project, contract=contract)
    calls = {"people": 0, "market": 0}

    def fake_people(conn, *, artifact_dir: Path, dry_run: bool) -> dict[str, object]:
        calls["people"] += 1
        return {"status": "blocked", "reason": "evidence pending"}

    def fake_market(conn, *, artifact_dir: Path, config_path: Path, dry_run: bool) -> dict[str, object]:
        calls["market"] += 1
        if calls["market"] == 1:
            raise RuntimeError("simulated interruption")
        return {"status": "pass", "events": 1}

    monkeypatch.setattr("getinfo.pipeline.contract_runner.collect_people_graph", fake_people)
    monkeypatch.setattr("getinfo.pipeline.contract_runner.collect_market_data", fake_market)

    first = run_contract(
        contract_path,
        project_root=project,
        dry_run=True,
        run_id="blocked_trace_resume_run",
    )
    contract["revision"] = 2
    contract["steps"][0]["resumable_result_statuses"] = ["blocked"]
    contract_path.write_text(json.dumps(contract), encoding="utf-8")
    second = run_contract(
        contract_path,
        project_root=project,
        dry_run=True,
        run_id="blocked_trace_resume_run",
        resume_from_step=1,
    )
    trace = read_jsonl(Path(second["artifact_dir"]) / "trace.jsonl")

    assert first["status"] == "failed"
    assert second["status"] == "passed"
    assert calls == {"people": 1, "market": 2}
    assert any(
        event.get("event") == "step.resumed_explicit"
        and event.get("step_id") == "collect_people"
        and event.get("verification_source") == "trace_result_sha256"
        for event in trace
    )


def test_contract_runner_does_not_expand_missing_analysis_scope_to_all_topics(
    tmp_path: Path,
    monkeypatch,
) -> None:
    project = tmp_path / "repo"
    contract_path = _write_minimal_contract_project(
        project,
        contract={
            "id": "missing_analysis_scope",
            "preflight": {
                "require_writable_artifacts": True,
                "forbid_enabled_providers": [],
            },
            "steps": [
                {
                    "id": "compile_scoped",
                    "type": "experiment.compile",
                    "topic_ids_from_analysis_run": True,
                }
            ],
        },
    )
    calls: list[dict[str, object]] = []

    def fake_compiler(conn, **kwargs):
        calls.append(dict(kwargs))
        return {"status": "pass", "prepared_request_count": 99}

    monkeypatch.setattr(
        "getinfo.pipeline.contract_runner.prepare_strict_experiment_requests",
        fake_compiler,
    )

    result = run_contract(
        contract_path,
        project_root=project,
        dry_run=True,
        run_id="missing_analysis_scope_run",
    )
    trace = read_jsonl(Path(result["artifact_dir"]) / "trace.jsonl")

    assert result["status"] == "failed"
    assert calls == []
    assert any(
        event.get("event") == "step.failed"
        and event.get("step_id") == "compile_scoped"
        and "missing_analysis_run_scope" in str(event.get("error") or "")
        for event in trace
    )


def test_contract_runner_accepts_explicit_quality_gated_partial_analysis_scope(
    tmp_path: Path,
    monkeypatch,
) -> None:
    project = tmp_path / "repo"
    contract_path = _write_minimal_contract_project(
        project,
        contract={
            "id": "partial_planning_scope",
            "preflight": {
                "require_writable_artifacts": True,
                "forbid_enabled_providers": [],
            },
            "steps": [
                {
                    "id": "planning_analysis",
                    "type": "daily_heavy.analyze",
                    "analysis_phase": "pre_experiment",
                    "topic_ids": ["topic_a", "topic_b", "topic_c"],
                    "required_result_statuses": ["partial_quality_failure"],
                    "required_result_minimums": {
                        "topic_artifact_count": 3,
                        "accepted_round_count": 27,
                        "expert_lens_depth_pass_count": 3,
                    },
                },
                {
                    "id": "execute_actions",
                    "type": "research_actions.execute",
                    "topic_ids_from_analysis_run": True,
                    "analysis_run_id_from_step": "planning_analysis",
                    "accepted_analysis_run_statuses": [
                        "completed",
                        "partial_quality_failure",
                    ],
                },
            ],
        },
    )
    calls: list[tuple[str, ...]] = []

    def fake_analysis(conn, **kwargs):
        conn.execute(
            """
            INSERT INTO analysis_runs
              (id, run_id, contract_id, status, selected_topics_json,
               started_at, finished_at, raw_json)
            VALUES ('analysis_planning_partial', ?, 'daily-heavy-intelligence',
                    'partial_quality_failure', ?, '2026-08-15T00:00:00Z',
                    '2026-08-15T00:01:00Z',
                    '{"analysis_phase":"pre_experiment"}')
            """,
            (kwargs["run_id"], json.dumps(list(kwargs["topic_ids"]))),
        )
        conn.commit()
        return {
            "status": "partial_quality_failure",
            "analysis_run_id": "analysis_planning_partial",
            "topic_artifact_count": 3,
            "accepted_round_count": 27,
            "expert_lens_depth_pass_count": 3,
        }

    def fake_actions(conn, **kwargs):
        calls.append(tuple(kwargs["topic_ids"]))
        return {"status": "pass", "completed_action_count": 3}

    monkeypatch.setattr(
        "getinfo.pipeline.contract_runner.run_daily_heavy_analysis",
        fake_analysis,
    )
    monkeypatch.setattr(
        "getinfo.pipeline.contract_runner.run_research_action_loop",
        fake_actions,
    )

    result = run_contract(
        contract_path,
        project_root=project,
        dry_run=False,
        run_id="partial_planning_scope_run",
    )

    assert result["status"] == "passed"
    assert calls == [("topic_a", "topic_b", "topic_c")]


def test_contract_runner_dispatches_governed_foresight_candidate_promotion(
    tmp_path: Path,
    monkeypatch,
) -> None:
    project = tmp_path / "repo"
    contract_path = _write_minimal_contract_project(
        project,
        contract={
            "id": "foresight_candidate_promotion",
            "preflight": {
                "require_writable_artifacts": True,
                "forbid_enabled_providers": [],
            },
            "steps": [
                {
                    "id": "promote_forecasts",
                    "type": "foresight.promote_candidates",
                    "limit": 7,
                }
            ],
        },
    )
    (project / "config/research-agents.yaml").write_text(
        json.dumps({"model_drivers": {}}),
        encoding="utf-8",
    )
    calls: list[dict[str, object]] = []

    def fake_promote(
        conn,
        *,
        artifact_dir: Path,
        config_path: Path,
        integrity_key: bytes,
        dry_run: bool,
        limit: int,
    ) -> dict[str, object]:
        calls.append(
            {
                "artifact_dir": artifact_dir,
                "config_path": config_path,
                "integrity_key": integrity_key,
                "dry_run": dry_run,
                "limit": limit,
            }
        )
        return {
            "status": "pass",
            "candidate_count": 1,
            "promoted_count": 1,
            "deferred_count": 0,
            "blocked_count": 0,
            "failed_count": 0,
        }

    monkeypatch.setenv(
        "GETINFO_HARNESS_INTEGRITY_KEY",
        "contract-foresight-integrity-key-with-at-least-32-bytes",
    )
    monkeypatch.setattr(
        "getinfo.pipeline.contract_runner.promote_foresight_candidates",
        fake_promote,
    )

    result = run_contract(
        contract_path,
        project_root=project,
        dry_run=False,
        run_id="foresight_promotion_run",
    )

    assert result["status"] == "passed"
    assert len(calls) == 1
    assert calls[0]["config_path"] == project / "config/research-agents.yaml"
    assert calls[0]["integrity_key"] == (
        b"contract-foresight-integrity-key-with-at-least-32-bytes"
    )
    assert calls[0]["dry_run"] is False
    assert calls[0]["limit"] == 7


def test_contract_runner_dispatches_active_topic_dossier_sync(
    tmp_path: Path,
    monkeypatch,
) -> None:
    project = tmp_path / "repo"
    contract_path = _write_minimal_contract_project(
        project,
        contract={
            "id": "active_topic_dossier_sync",
            "preflight": {
                "require_writable_artifacts": True,
                "forbid_enabled_providers": [],
            },
            "steps": [
                {
                    "id": "sync_active_topics",
                    "type": "dossier.sync_active_topics",
                    "limit": 6,
                    "required_result_statuses": [
                        "pass",
                        "partial",
                        "no_candidates",
                    ],
                }
            ],
        },
    )
    calls: list[dict[str, object]] = []

    def fake_sync(
        conn,
        *,
        run_id: str,
        limit: int,
        dry_run: bool,
    ) -> dict[str, object]:
        calls.append(
            {
                "run_id": run_id,
                "limit": limit,
                "dry_run": dry_run,
            }
        )
        return {
            "status": "partial",
            "eligible_topic_count": 2,
            "synced_topic_count": 1,
            "failed_topic_count": 1,
            "dossier_ids": ["dossier_topic_one"],
        }

    monkeypatch.setattr(
        "getinfo.pipeline.contract_runner.sync_active_topics_to_dossiers",
        fake_sync,
    )

    result = run_contract(
        contract_path,
        project_root=project,
        dry_run=False,
        run_id="active_topic_sync_run",
    )

    assert result["status"] == "passed"
    assert calls == [
        {
            "run_id": "active_topic_sync_run",
            "limit": 6,
            "dry_run": False,
        }
    ]


def test_contract_runner_keeps_analysis_topics_and_dossiers_in_one_batch(
    tmp_path: Path,
    monkeypatch,
) -> None:
    project = tmp_path / "repo"
    contract_path = _write_minimal_contract_project(
        project,
        contract={
            "id": "same_batch_projection",
            "preflight": {
                "require_writable_artifacts": True,
                "forbid_enabled_providers": [],
            },
            "steps": [
                {
                    "id": "post_analysis",
                    "type": "daily_heavy.analyze",
                    "analysis_phase": "post_experiment",
                    "topic_ids": ["topic_a", "topic_b", "topic_c"],
                },
                {
                    "id": "promote_post",
                    "type": "signal.promote_analysis_ready",
                    "current_run_only": True,
                    "analysis_run_id_from_step": "post_analysis",
                },
                {
                    "id": "sync_dossiers",
                    "type": "dossier.sync_active_topics",
                    "analysis_run_id_from_step": "post_analysis",
                },
                {
                    "id": "render_report",
                    "type": "report.generate",
                    "analysis_run_id_from_step": "post_analysis",
                    "dossier_ids_from_step": "sync_dossiers",
                    "dossier_topic_mapping_from_step": "sync_dossiers",
                },
                {
                    "id": "export_studyos",
                    "type": "studyos.export_dossiers",
                    "dossier_ids_from_step": "sync_dossiers",
                },
                {
                    "id": "export_zotero",
                    "type": "zotero.export_dossier_papers",
                    "dossier_ids_from_step": "sync_dossiers",
                },
            ],
        },
    )
    calls: dict[str, object] = {}

    def fake_analysis(
        conn,
        *,
        run_id: str,
        artifact_dir: Path,
        top_clusters: int,
        ai_mode: str | None,
        analysis_phase: str,
        topic_ids: tuple[str, ...],
    ) -> dict[str, object]:
        conn.execute(
            """
            INSERT INTO analysis_runs
              (id, run_id, contract_id, status, selected_topics_json,
               started_at, finished_at, raw_json)
            VALUES ('analysis_post_fixture', ?, 'daily-heavy-intelligence',
                    'completed', ?, '2026-08-12T00:00:00Z',
                    '2026-08-12T00:01:00Z',
                    '{"analysis_phase":"post_experiment"}')
            """,
            (run_id, json.dumps(list(topic_ids))),
        )
        conn.commit()
        return {
            "status": "pass",
            "analysis_run_id": "analysis_post_fixture",
            "analysis_phase": analysis_phase,
            "analysis_artifact_count": 3,
        }

    def fake_promotion(conn, **kwargs):
        calls["promotion_analysis_run_id"] = kwargs.get("analysis_run_id")
        return {"status": "pass", "summary": {"promotedSignalEventCount": 3}}

    def fake_sync(conn, *, run_id, limit, dry_run, topic_ids, analysis_run_id):
        calls["sync_topic_ids"] = topic_ids
        calls["sync_analysis_run_id"] = analysis_run_id
        return {
            "status": "pass",
            "eligible_topic_count": 3,
            "synced_topic_count": 3,
            "dossier_ids": ["dossier_a", "dossier_b", "dossier_c"],
            "topic_results": [
                {"dossier_id": "dossier_a", "topic_id": "topic_a"},
                {"dossier_id": "dossier_b", "topic_id": "topic_b"},
                {"dossier_id": "dossier_c", "topic_id": "topic_c"},
            ],
        }

    def fake_studyos(conn, **kwargs):
        calls["studyos_dossier_ids"] = kwargs.get("dossier_ids")
        return {"status": "pass", "exported_count": 3}

    def fake_zotero(conn, **kwargs):
        calls["zotero_dossier_ids"] = kwargs.get("dossier_ids")
        return {"status": "pass", "dossier_count": 3, "publication_count": 2}

    def fake_report(conn, **kwargs):
        calls["report_analysis_run_id"] = kwargs.get("analysis_run_id")
        calls["report_dossier_ids"] = kwargs.get("expected_dossier_ids")
        calls["report_dossier_topic_mapping"] = kwargs.get(
            "expected_dossier_topic_mapping"
        )
        return {"status": "pass", "outputs": []}

    monkeypatch.setattr(
        "getinfo.pipeline.contract_runner.run_daily_heavy_analysis",
        fake_analysis,
    )
    monkeypatch.setattr(
        "getinfo.pipeline.contract_runner.promote_analysis_ready_signals",
        fake_promotion,
    )
    monkeypatch.setattr(
        "getinfo.pipeline.contract_runner.sync_active_topics_to_dossiers",
        fake_sync,
    )
    monkeypatch.setattr(
        "getinfo.pipeline.contract_runner.export_dossiers_to_studyos",
        fake_studyos,
    )
    monkeypatch.setattr(
        "getinfo.pipeline.contract_runner.export_dossier_papers_to_zotero",
        fake_zotero,
    )
    monkeypatch.setattr(
        "getinfo.pipeline.contract_runner.build_report_family",
        fake_report,
    )

    result = run_contract(
        contract_path,
        project_root=project,
        dry_run=False,
        run_id="same_batch_run",
    )

    assert result["status"] == "passed"
    assert calls == {
        "promotion_analysis_run_id": "analysis_post_fixture",
        "sync_topic_ids": ("topic_a", "topic_b", "topic_c"),
        "sync_analysis_run_id": "analysis_post_fixture",
        "report_analysis_run_id": "analysis_post_fixture",
        "report_dossier_ids": ("dossier_a", "dossier_b", "dossier_c"),
        "report_dossier_topic_mapping": (
            ("dossier_a", "topic_a"),
            ("dossier_b", "topic_b"),
            ("dossier_c", "topic_c"),
        ),
        "studyos_dossier_ids": ("dossier_a", "dossier_b", "dossier_c"),
        "zotero_dossier_ids": ("dossier_a", "dossier_b", "dossier_c"),
    }


def test_production_research_contracts_sync_dossiers_before_foresight() -> None:
    root = Path(__file__).resolve().parents[1]
    for relative_path in (
        "contracts/daily-heavy-intelligence.yaml",
        "contracts/research-institute-cycle.yaml",
    ):
        contract = json.loads((root / relative_path).read_text(encoding="utf-8"))
        step_types = [str(step["type"]) for step in contract["steps"]]
        sync_index = step_types.index("dossier.sync_active_topics")
        promotion_index = step_types.index("foresight.promote_candidates")

        assert sync_index < promotion_index
        assert contract["steps"][sync_index]["required_result_statuses"] == [
            "pass",
            "partial",
            "no_candidates",
        ]
        assert contract["steps"][promotion_index]["required_result_statuses"] == [
            "pass",
            "no_candidates",
            "planned",
        ]
        export_index = step_types.index("studyos.export_dossiers")
        assert promotion_index < export_index
        zotero_index = step_types.index("zotero.export_dossier_papers")
        assert export_index < zotero_index


def test_production_daily_research_contract_enforces_true_research_acceptance() -> None:
    root = Path(__file__).resolve().parents[1]
    contract = json.loads(
        (root / "contracts/production-daily-research.yaml").read_text(
            encoding="utf-8"
        )
    )
    steps = {str(step["id"]): step for step in contract["steps"]}

    assert steps["run_pre_experiment_analysis"]["required_result_statuses"] == [
        "pass",
        "partial_quality_failure",
    ]
    assert steps["run_pre_experiment_analysis"]["required_result_minimums"] == {
        "topic_artifact_count": 3,
        "accepted_round_count": 27,
        "expert_lens_depth_pass_count": 3,
    }
    assert steps["execute_topic_research_actions"]["required_result_statuses"] == [
        "pass"
    ]
    assert steps["execute_topic_research_actions"]["required_result_minimums"] == {
        "completed_action_count": 3
    }
    for step_id in (
        "execute_topic_research_actions",
        "execute_research_action_exploration",
        "refresh_invention_after_research_actions",
        "rerun_pre_experiment_analysis",
    ):
        assert steps[step_id]["accepted_analysis_run_statuses"] == [
            "completed",
            "partial_quality_failure",
        ]
    for step_id in (
        "execute_record_specific_research",
        "execute_research_action_exploration",
    ):
        assert steps[step_id]["resumable_result_statuses"] == [
            "pass",
            "partial",
            "blocked",
            "deferred",
        ]
    for step_id in (
        "rerun_pre_experiment_analysis",
        "run_post_experiment_analysis",
    ):
        assert steps[step_id]["required_result_statuses"] == ["pass"]
        assert steps[step_id]["required_result_minimums"] == {
            "analysis_artifact_count": 3,
            "expert_lens_depth_pass_count": 3,
        }
    assert steps["sync_qualified_topics_to_dossiers"][
        "required_result_statuses"
    ] == ["pass"]
    assert steps["sync_qualified_topics_to_dossiers"][
        "required_result_minimums"
    ] == {"eligible_topic_count": 3, "synced_topic_count": 3}
    assert steps["sync_qualified_topics_to_dossiers"][
        "topic_ids_from_analysis_run"
    ] is True
    assert steps["sync_qualified_topics_to_dossiers"][
        "analysis_run_id_from_step"
    ] == (
        "run_post_experiment_analysis"
    )
    for step_id, phase in (
        ("promote_analysis_ready_signals", "pre_experiment"),
        ("promote_post_experiment_analysis", "post_experiment"),
    ):
        assert steps[step_id]["current_run_only"] is True
        expected_source_step = (
            "rerun_pre_experiment_analysis"
            if phase == "pre_experiment"
            else "run_post_experiment_analysis"
        )
        assert steps[step_id]["analysis_run_id_from_step"] == expected_source_step
        assert steps[step_id]["required_result_statuses"] == ["pass"]
        assert steps[step_id]["required_result_minimums"] == {
            "summary.promotedSignalEventCount": 3
        }
    assert steps["generate_daily_reader_family"]["required_result_statuses"] == [
        "pass"
    ]
    assert steps["generate_daily_reader_family"]["dossier_ids_from_step"] == (
        "sync_qualified_topics_to_dossiers"
    )
    assert steps["generate_daily_reader_family"][
        "dossier_topic_mapping_from_step"
    ] == "sync_qualified_topics_to_dossiers"
    assert steps["generate_daily_reader_family"]["required_result_minimums"] == {
        "headline_count": 20,
        "dossier_count": 3,
        "distinct_dossier_topic_count": 3,
        "output_file_count": 6,
    }
    assert steps["export_reader_family_to_studyos"][
        "required_result_minimums"
    ] == {"exported_count": 3, "output_file_count": 3}
    assert steps["export_dossiers_to_studyos"]["dossier_ids_from_step"] == (
        "sync_qualified_topics_to_dossiers"
    )
    assert steps["export_dossiers_to_studyos"][
        "required_result_minimums"
    ] == {"exported_count": 3, "output_file_count": 9}
    assert steps["export_dossier_papers_to_zotero"]["dossier_ids_from_step"] == (
        "sync_qualified_topics_to_dossiers"
    )
    assert steps["export_dossier_papers_to_zotero"][
        "required_result_minimums"
    ] == {
        "dossier_count": 3,
        "requested_dossier_count": 3,
        "representation_receipt_count": 3,
        "current_run_bound_dossier_count": 3,
        "direct_identifier_representation_count": 3,
        "publication_count": 1,
        "represented_dossier_count": 3,
        "output_file_count": 3,
    }
    assert steps["summarize_daily_source_health"][
        "required_result_statuses"
    ] == ["pass"]
    assert steps["summarize_daily_source_health"][
        "required_result_minimums"
    ] == {
        "source_count": 1,
        "observed_source_count": 1,
        "successful_source_count": 1,
    }


def test_daily_heavy_expands_grounded_opportunities_before_ranking() -> None:
    root = Path(__file__).resolve().parents[1]
    contract = json.loads(
        (root / "contracts/daily-heavy-intelligence.yaml").read_text(encoding="utf-8")
    )
    step_types = [str(step["type"]) for step in contract["steps"]]

    grounding_index = step_types.index("document_grounding.ensure")
    opportunity_index = step_types.index("opportunity_events.expand")
    candidate_index = step_types.index("candidate_queue.build")

    assert grounding_index < opportunity_index < candidate_index
    opportunity_step = contract["steps"][opportunity_index]
    assert opportunity_step["ai_mode"] == "dynamic"
    assert opportunity_step["profile_path"] == "config/personal-opportunity-profile.yaml"
    assert opportunity_step["required_result_statuses"] == [
        "pass",
        "no_candidates",
        "partial",
    ]


def test_opportunity_watch_contract_runs_discovery_verification_and_refresh() -> None:
    root = Path(__file__).resolve().parents[1]
    contract = json.loads(
        (root / "contracts/opportunity-watch.yaml").read_text(encoding="utf-8")
    )
    steps = {str(step["id"]): step for step in contract["steps"]}
    ordered_types = [str(step["type"]) for step in contract["steps"]]

    assert contract["id"] == "opportunity_watch"
    assert steps["plan_opportunity_sources"]["domain_ids"] == [
        "domain_developer_opportunities"
    ]
    assert ordered_types.count("opportunity_events.expand") == 2
    assert steps["claim_due_opportunity_sources"]["type"] == (
        "source_dispatch.claim_due"
    )
    assert steps["claim_due_opportunity_sources"]["max_sources"] == 12
    assert steps["scan_opportunity_sources"]["dispatch_from"] == (
        "claim_due_opportunity_sources"
    )
    assert ordered_types.index("collector.source_coverage") < ordered_types.index(
        "opportunity_events.expand"
    )
    assert steps["schedule_opportunity_verification"]["generated_by"] == (
        "opportunity_events.expand"
    )
    assert steps["expand_opportunity_events"]["due_only"] is True
    assert steps["refresh_verified_opportunity_events"]["due_only"] is False
    assert steps["execute_opportunity_verification"]["require_queued"] is True
    assert steps["opportunity_watch_quality_gate"]["type"] == (
        "opportunity_events.quality_gate"
    )
    assert steps["opportunity_watch_quality_gate"]["required_result_statuses"] == [
        "pass",
        "no_candidates",
    ]
    assert steps["opportunity_watch_quality_gate"]["min_verified_events"] == 1
    schedules = json.loads(
        (root / "config/schedules.yaml").read_text(encoding="utf-8")
    )["schedules"]
    schedule = next(item for item in schedules if item["id"] == "opportunity_watch")
    assert schedule["systemd_timer"] == "getinfo-opportunity-watch.timer"
    assert schedule["cadence"] == "4h"
    assert "OnUnitActiveSec=4h" in (
        root / "systemd/getinfo-opportunity-watch.timer"
    ).read_text(encoding="utf-8")


def test_dossier_research_note_is_registered_as_private_product() -> None:
    root = Path(__file__).resolve().parents[1]
    config = json.loads(
        (root / "config/output-products.yaml").read_text(encoding="utf-8")
    )
    products = {str(item["id"]): item for item in config["products"]}

    dossier_product = products["dossier_research_note"]
    assert dossier_product["default_formats"] == ["markdown", "html"]
    assert dossier_product["target_channels"] == ["studyos_export", "webui"]
    assert dossier_product["publish_policy"] == "private_auto"
    assert "evidence_ledger" in dossier_product["sections"]
    assert "experiment_ledger" in dossier_product["sections"]


def test_public_source_coverage_is_bounded_by_adaptive_due_source_dispatch() -> None:
    root = Path(__file__).resolve().parents[1]
    contract = json.loads(
        (root / "contracts/public-source-coverage.yaml").read_text(encoding="utf-8")
    )
    steps = {str(item["id"]): item for item in contract["steps"]}
    ordered_ids = [str(item["id"]) for item in contract["steps"]]

    sweep = steps["sweep_due_public_sources"]
    assert ordered_ids.index("sweep_due_public_sources") < ordered_ids.index(
        "build_source_coverage_candidates"
    )
    assert sweep["type"] == "source_dispatch.coverage_sweep"
    assert sweep["max_batches"] == 20
    assert sweep["max_sources"] == 24
    assert sweep["max_requests"] == 80
    assert sweep["max_per_host"] == 2
    assert sweep["max_wall_seconds"] == 300
    assert sweep["max_bytes"] == 67108864

    schedules = json.loads(
        (root / "config/schedules.yaml").read_text(encoding="utf-8")
    )["schedules"]
    schedule = next(item for item in schedules if item["id"] == "adaptive_public_source_refresh")
    assert schedule["contract"] == "contracts/public-source-coverage.yaml"
    assert schedule["systemd_timer"] == "getinfo-public-source-coverage.timer"
    assert "OnUnitActiveSec=15m" in (
        root / "systemd/getinfo-public-source-coverage.timer"
    ).read_text(encoding="utf-8")


def test_contract_runner_invalidates_step_receipt_when_contract_changes(tmp_path: Path, monkeypatch) -> None:
    project = tmp_path / "repo"
    contract = {
        "id": "contract_change",
        "preflight": {"require_writable_artifacts": True, "forbid_enabled_providers": []},
        "steps": [{"id": "collect_people", "type": "collector.people_graph", "revision": 1}],
    }
    contract_path = _write_minimal_contract_project(project, contract=contract)
    calls = {"people": 0}

    def fake_people(conn, *, artifact_dir: Path, dry_run: bool) -> dict[str, object]:
        calls["people"] += 1
        return {"status": "pass", "people": calls["people"]}

    monkeypatch.setattr("getinfo.pipeline.contract_runner.collect_people_graph", fake_people)

    run_contract(contract_path, project_root=project, dry_run=True, run_id="contract_change_run")
    contract["steps"][0]["revision"] = 2
    contract_path.write_text(json.dumps(contract), encoding="utf-8")
    second = run_contract(contract_path, project_root=project, dry_run=True, run_id="contract_change_run")

    assert second["status"] == "passed"
    assert calls["people"] == 2


def test_contract_runner_blocks_after_required_result_status_mismatch(tmp_path: Path) -> None:
    project = tmp_path / "repo"
    contract_path = _write_minimal_contract_project(
        project,
        contract={
            "id": "required_result_gate",
            "preflight": {"require_writable_artifacts": True, "forbid_enabled_providers": []},
            "steps": [
                {
                    "id": "audit_expert_corpus",
                    "type": "quality.noop",
                    "required_result_statuses": ["accepted"],
                },
                {"id": "must_not_run", "type": "quality.noop"},
            ],
        },
    )

    result = run_contract(
        contract_path,
        project_root=project,
        dry_run=True,
        run_id="required_result_gate_run",
    )
    trace = read_jsonl(Path(result["artifact_dir"]) / "trace.jsonl")

    assert result["status"] == "blocked_quality_gate"
    assert any(
        event.get("event") == "step.quality_gate_blocked"
        and event.get("step_id") == "audit_expert_corpus"
        and event.get("actual_status") == "pass"
        and event.get("required_statuses") == ["accepted"]
        for event in trace
    )
    assert not any(
        event.get("event") in {"step.started", "step.completed"}
        and event.get("step_id") == "must_not_run"
        for event in trace
    )
    assert not (
        Path(result["artifact_dir"])
        / "step-receipts"
        / "000-audit-expert-corpus.json"
    ).exists()


def test_contract_runner_blocks_when_required_result_minimum_is_missing(tmp_path: Path) -> None:
    project = tmp_path / "repo"
    contract_path = _write_minimal_contract_project(
        project,
        contract={
            "id": "required_result_minimum_gate",
            "preflight": {"require_writable_artifacts": True, "forbid_enabled_providers": []},
            "steps": [
                {
                    "id": "empty_analysis",
                    "type": "quality.noop",
                    "required_result_statuses": ["pass"],
                    "required_result_minimums": {"analysis_artifact_count": 1},
                },
                {"id": "must_not_run", "type": "quality.noop"},
            ],
        },
    )

    result = run_contract(
        contract_path,
        project_root=project,
        dry_run=True,
        run_id="required_result_minimum_gate_run",
    )
    trace = read_jsonl(Path(result["artifact_dir"]) / "trace.jsonl")

    assert result["status"] == "blocked_quality_gate"
    gate = next(event for event in trace if event.get("event") == "step.quality_gate_blocked")
    assert gate["step_id"] == "empty_analysis"
    assert gate["result_minimum_failures"] == [
        {
            "field": "analysis_artifact_count",
            "actual": None,
            "minimum": 1.0,
            "reason": "missing_or_non_numeric",
        }
    ]
    assert not any(
        event.get("event") in {"step.started", "step.completed"}
        and event.get("step_id") == "must_not_run"
        for event in trace
    )
    assert not (
        Path(result["artifact_dir"])
        / "step-receipts"
        / "000-empty-analysis.json"
    ).exists()


def test_contract_runner_invalidates_step_receipt_when_config_changes(tmp_path: Path, monkeypatch) -> None:
    project = tmp_path / "repo"
    contract_path = _write_minimal_contract_project(
        project,
        contract={
            "id": "config_change",
            "preflight": {"require_writable_artifacts": True, "forbid_enabled_providers": []},
            "steps": [{"id": "collect_people", "type": "collector.people_graph"}],
        },
    )
    calls = {"people": 0}

    def fake_people(conn, *, artifact_dir: Path, dry_run: bool) -> dict[str, object]:
        calls["people"] += 1
        return {"status": "pass", "people": calls["people"]}

    monkeypatch.setattr("getinfo.pipeline.contract_runner.collect_people_graph", fake_people)

    run_contract(contract_path, project_root=project, dry_run=True, run_id="config_change_run")
    (project / "config/people-registry.yaml").write_text(
        json.dumps({"people": [{"id": "person_new", "name": "New Researcher"}]}),
        encoding="utf-8",
    )
    second = run_contract(contract_path, project_root=project, dry_run=True, run_id="config_change_run")

    assert second["status"] == "passed"
    assert calls["people"] == 2


def test_dry_run_daily_contract_creates_trace_and_capsule(tmp_path: Path) -> None:
    project = Path.cwd()
    result = run_contract(project / "contracts/daily.yaml", project_root=project, dry_run=True, run_id="test_run")

    assert result["status"] == "passed"
    artifact_dir = Path(result["artifact_dir"])
    assert artifact_dir.exists()
    assert (artifact_dir / "trace.jsonl").exists()
    assert (artifact_dir / "run.sqlite").exists()

    events = read_jsonl(artifact_dir / "trace.jsonl")
    assert any(event["event"] == "preflight.passed" for event in events)
    assert any(event["event"] == "run.finished" for event in events)

    with sqlite3.connect(artifact_dir / "run.sqlite") as conn:
        run = conn.execute("SELECT status FROM runs WHERE id = ?", ("test_run",)).fetchone()
        candidate_count = conn.execute("SELECT COUNT(*) FROM candidate_items").fetchone()[0]
        score_count = conn.execute("SELECT COUNT(*) FROM signal_scores").fetchone()[0]
    assert run is not None
    assert run[0] == "passed"
    assert candidate_count == 0
    assert score_count == 0


def test_run_contract_script_help_bootstraps_repo_src_without_pythonpath() -> None:
    project = Path.cwd()
    result = subprocess.run(
        [sys.executable, "scripts/run_contract.py", "--help"],
        cwd=project,
        env={"PATH": "/usr/bin:/bin"},
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0
    assert "--contract" in result.stdout
    assert "--project-root" in result.stdout
    assert "--run-id" in result.stdout


def test_dry_run_source_discovery_creates_codex_rerank_trace() -> None:
    project = Path.cwd()
    result = run_contract(
        project / "contracts/source-discovery.yaml",
        project_root=project,
        dry_run=True,
        run_id="test_source_discovery_rerank",
    )

    artifact_dir = Path(result["artifact_dir"])
    trace = read_jsonl(artifact_dir / "trace.jsonl")

    assert result["status"] == "passed"
    assert (artifact_dir / "codex-codex_light_rerank.jsonl").exists()
    assert any(
        event.get("step_id") == "codex_light_rerank" and event.get("event") == "step.completed"
        for event in trace
    )


def test_dry_run_skips_codex_auth_requirement(tmp_path: Path) -> None:
    project = tmp_path
    (project / "config").mkdir()
    (project / "contracts").mkdir()
    (project / "config/models.yaml").write_text(json.dumps({"providers": {}}), encoding="utf-8")
    (project / "config/sources-registry.yaml").write_text(json.dumps({"sources": []}), encoding="utf-8")
    (project / "config/people-registry.yaml").write_text(json.dumps({"people": []}), encoding="utf-8")
    contract = {
        "id": "codex_dry_run",
        "preflight": {
            "require_writable_artifacts": True,
            "forbid_enabled_providers": [],
            "require_codex_auth": True,
        },
        "steps": [{"id": "rerank", "type": "codex.rerank", "limit": 10}],
    }
    contract_path = project / "contracts/codex-dry-run.yaml"
    contract_path.write_text(json.dumps(contract), encoding="utf-8")

    result = run_contract(contract_path, project_root=project, dry_run=True, run_id="codex_dry_run")
    trace = read_jsonl(Path(result["artifact_dir"]) / "trace.jsonl")

    assert result["status"] == "passed"
    assert any(
        check == {"check": "codex_auth", "status": "skipped_dry_run"}
        for event in trace
        if event["event"] == "preflight.passed"
        for check in event["checks"]
    )


def test_contract_runner_uses_runtime_profile_artifact_root(tmp_path: Path, monkeypatch) -> None:
    project = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    (project / "config").mkdir(parents=True)
    (project / "contracts").mkdir()
    (project / "config/models.yaml").write_text(json.dumps({"providers": {}}), encoding="utf-8")
    (project / "config/sources-registry.yaml").write_text(json.dumps({"sources": []}), encoding="utf-8")
    (project / "config/people-registry.yaml").write_text(json.dumps({"people": []}), encoding="utf-8")
    contract = {
        "id": "runtime_profile_contract",
        "preflight": {"require_writable_artifacts": True, "forbid_enabled_providers": []},
        "steps": [{"id": "noop", "type": "collector.noop", "source_id": "src_noop"}],
    }
    contract_path = project / "contracts/runtime-profile.yaml"
    contract_path.write_text(json.dumps(contract), encoding="utf-8")
    monkeypatch.setenv("GETINFO_RUNTIME_PROFILE", "portable_pc")
    monkeypatch.setenv("GETINFO_HOME", str(runtime))

    result = run_contract(
        contract_path,
        project_root=project,
        dry_run=True,
        run_id="runtime_profile_run",
    )

    artifact_dir = Path(result["artifact_dir"])
    assert result["status"] == "passed"
    assert artifact_dir.is_relative_to(runtime / "artifacts" / "runs")
    assert (artifact_dir / "run.sqlite").exists()


def test_contract_runner_preflight_uses_resolved_runtime_profile_environment(
    tmp_path: Path,
    monkeypatch,
) -> None:
    project = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    contract_path = _write_minimal_contract_project(
        project,
        contract={
            "id": "runtime_preflight_contract",
            "preflight": {
                "require_writable_artifacts": True,
                "forbid_enabled_providers": [],
            },
            "steps": [],
        },
    )
    monkeypatch.setenv("GETINFO_RUNTIME_PROFILE", "portable_pc")
    monkeypatch.setenv("GETINFO_HOME", str(runtime))
    monkeypatch.setenv("GETINFO_CPA_BASE_URL", "http://127.0.0.1:18317/v1")
    observed: dict[str, str] = {}

    def fake_preflight(*args, **kwargs):
        observed.update(kwargs["env"])
        return [{"check": "runtime_profile", "status": "pass"}]

    monkeypatch.setattr(
        "getinfo.pipeline.contract_runner.run_preflight",
        fake_preflight,
    )

    result = run_contract(
        contract_path,
        project_root=project,
        dry_run=True,
        run_id="runtime_preflight_run",
    )

    assert result["status"] == "passed"
    assert observed["GETINFO_RUNTIME_PROFILE"] == "portable_pc"
    assert observed["GETINFO_HOME"] == str(runtime.resolve())
    assert observed["GETINFO_CPA_BASE_URL"] == "http://127.0.0.1:18317/v1"


def test_contract_runner_passes_runtime_profile_report_root(tmp_path: Path, monkeypatch) -> None:
    project = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    (project / "config").mkdir(parents=True)
    (project / "contracts").mkdir()
    (project / "config/models.yaml").write_text(json.dumps({"providers": {}}), encoding="utf-8")
    (project / "config/sources-registry.yaml").write_text(json.dumps({"sources": []}), encoding="utf-8")
    (project / "config/people-registry.yaml").write_text(json.dumps({"people": []}), encoding="utf-8")
    (project / "config/output-products.yaml").write_text(json.dumps({"products": []}), encoding="utf-8")
    contract = {
        "id": "runtime_report_profile_contract",
        "preflight": {"require_writable_artifacts": True, "forbid_enabled_providers": []},
        "steps": [
            {
                "id": "report",
                "type": "report.generate",
                "products_path": "config/output-products.yaml",
                "product_ids": ["ai_daily_brief_obsidian_private"],
            }
        ],
    }
    contract_path = project / "contracts/runtime-report-profile.yaml"
    contract_path.write_text(json.dumps(contract), encoding="utf-8")
    monkeypatch.setenv("GETINFO_RUNTIME_PROFILE", "portable_pc")
    monkeypatch.setenv("GETINFO_HOME", str(runtime))
    seen: dict[str, Path] = {}

    def fake_build_report_family(conn, **kwargs):
        seen["report_root"] = kwargs["report_root"]
        seen["artifact_dir"] = kwargs["artifact_dir"]
        return {"status": "pass", "report_dir": str(kwargs["report_root"] / "2026-06-04"), "outputs": []}

    monkeypatch.setattr("getinfo.pipeline.contract_runner.build_report_family", fake_build_report_family)

    result = run_contract(
        contract_path,
        project_root=project,
        dry_run=False,
        run_id="runtime_report_profile_run",
    )

    assert result["status"] == "passed"
    assert seen["report_root"] == runtime / "artifacts" / "reports"
    assert seen["artifact_dir"].is_relative_to(runtime / "artifacts" / "runs")


def test_contract_runner_routes_legacy_execute_alias_to_strict_lifecycle(
    tmp_path: Path, monkeypatch
) -> None:
    project = tmp_path
    (project / "config").mkdir()
    (project / "contracts").mkdir()
    (project / "config/models.yaml").write_text(json.dumps({"providers": {}}), encoding="utf-8")
    (project / "config/sources-registry.yaml").write_text(json.dumps({"sources": []}), encoding="utf-8")
    (project / "config/people-registry.yaml").write_text(json.dumps({"people": []}), encoding="utf-8")
    calls: dict[str, object] = {}

    def fake_lifecycle(conn, **kwargs) -> dict[str, object]:
        run_id = kwargs["run_id"]
        artifact_dir = kwargs["artifact_dir"]
        limit = kwargs["limit"]
        budget_points = kwargs["budget_points"]
        calls["run_id"] = run_id
        calls["artifact_dir"] = artifact_dir
        calls["limit"] = limit
        calls["budget_points"] = budget_points
        return {"status": "pass", "executed_count": 1, "budget_used": 1}

    monkeypatch.setattr(
        "getinfo.pipeline.contract_runner.run_strict_experiment_lifecycles",
        fake_lifecycle,
    )
    contract = {
        "id": "experiment_execute_test",
        "preflight": {
            "require_writable_artifacts": True,
            "forbid_enabled_providers": [],
            "require_codex_auth": False,
        },
        "steps": [{"id": "execute_ready", "type": "experiment.execute", "limit": 7, "budget_points": 2}],
    }
    contract_path = project / "contracts/experiment-execute-test.yaml"
    contract_path.write_text(json.dumps(contract), encoding="utf-8")

    result = run_contract(contract_path, project_root=project, dry_run=True, run_id="experiment_execute_test_run")
    trace = read_jsonl(Path(result["artifact_dir"]) / "trace.jsonl")

    assert result["status"] == "passed"
    assert calls["run_id"] == "experiment_execute_test_run"
    assert calls["limit"] == 7
    assert calls["budget_points"] == 2
    assert any(
        event.get("event") == "step.completed"
        and event.get("step_id") == "execute_ready"
        and event.get("result", {}).get("executed_count") == 1
        for event in trace
    )


def test_contract_runner_routes_legacy_decide_alias_to_strict_lifecycle(
    tmp_path: Path, monkeypatch
) -> None:
    project = tmp_path
    (project / "config").mkdir()
    (project / "contracts").mkdir()
    (project / "config/models.yaml").write_text(json.dumps({"providers": {}}), encoding="utf-8")
    (project / "config/sources-registry.yaml").write_text(json.dumps({"sources": []}), encoding="utf-8")
    (project / "config/people-registry.yaml").write_text(json.dumps({"people": []}), encoding="utf-8")
    calls: dict[str, object] = {}

    def fake_lifecycle(conn, **kwargs) -> dict[str, object]:
        run_id = kwargs["run_id"]
        artifact_dir = kwargs["artifact_dir"]
        limit = kwargs["limit"]
        calls["run_id"] = run_id
        calls["artifact_dir"] = artifact_dir
        calls["limit"] = limit
        return {"status": "pass", "decision_count": 1, "keep_proposal_count": 1}

    monkeypatch.setattr(
        "getinfo.pipeline.contract_runner.run_strict_experiment_lifecycles",
        fake_lifecycle,
    )
    contract = {
        "id": "experiment_decide_test",
        "preflight": {
            "require_writable_artifacts": True,
            "forbid_enabled_providers": [],
            "require_codex_auth": False,
        },
        "steps": [{"id": "decide_experiments", "type": "experiment.decide", "limit": 9}],
    }
    contract_path = project / "contracts/experiment-decide-test.yaml"
    contract_path.write_text(json.dumps(contract), encoding="utf-8")

    result = run_contract(contract_path, project_root=project, dry_run=True, run_id="experiment_decide_test_run")
    trace = read_jsonl(Path(result["artifact_dir"]) / "trace.jsonl")

    assert result["status"] == "passed"
    assert calls["run_id"] == "experiment_decide_test_run"
    assert calls["limit"] == 9
    assert any(
        event.get("event") == "step.completed"
        and event.get("step_id") == "decide_experiments"
        and event.get("result", {}).get("decision_count") == 1
        for event in trace
    )


def test_contract_runner_prepares_then_routes_execution_to_strict_service(
    tmp_path: Path,
    monkeypatch,
) -> None:
    project = tmp_path
    (project / "config").mkdir()
    (project / "contracts").mkdir()
    (project / "config/models.yaml").write_text(json.dumps({"providers": {}}), encoding="utf-8")
    (project / "config/sources-registry.yaml").write_text(json.dumps({"sources": []}), encoding="utf-8")
    (project / "config/people-registry.yaml").write_text(json.dumps({"people": []}), encoding="utf-8")
    lifecycle_calls: list[dict[str, object]] = []
    compiler_calls: list[dict[str, object]] = []

    def fake_lifecycle(conn, **kwargs):
        lifecycle_calls.append(dict(kwargs))
        return {
            "status": "pass",
            "experiment_count": 1,
            "executed_count": 1,
            "decision_count": 1,
        }

    def fake_compiler(conn, **kwargs):
        compiler_calls.append(dict(kwargs))
        return {
            "status": "pass",
            "prepared_request_count": 1,
            "ready_count": 1,
        }

    monkeypatch.setattr(
        "getinfo.pipeline.contract_runner.run_strict_experiment_lifecycles",
        fake_lifecycle,
    )
    monkeypatch.setattr(
        "getinfo.pipeline.contract_runner.prepare_strict_experiment_requests",
        fake_compiler,
    )
    topic_ids = ["topic_kernel_design_autoresearch"]
    contract = {
        "id": "targeted_experiment_stages",
        "preflight": {"require_writable_artifacts": True, "forbid_enabled_providers": []},
        "steps": [
            {
                "id": "compile",
                "type": "experiment.compile",
                "topic_ids": topic_ids,
                "benchmark_profiles": ["evidence_bound_promotion"],
            },
            {"id": "execute", "type": "experiment.execute", "topic_ids": topic_ids},
            {"id": "decide", "type": "experiment.decide", "topic_ids": topic_ids},
        ],
    }
    contract_path = project / "contracts/targeted-experiment-stages.yaml"
    contract_path.write_text(json.dumps(contract), encoding="utf-8")

    result = run_contract(
        contract_path,
        project_root=project,
        dry_run=True,
        run_id="targeted_experiment_run",
    )

    assert result["status"] == "passed"
    assert len(compiler_calls) == 1
    assert len(lifecycle_calls) == 2
    assert compiler_calls[0]["topic_ids"] == (
        "topic_kernel_design_autoresearch",
    )
    assert all(
        call["topic_ids"] == ("topic_kernel_design_autoresearch",)
        for call in lifecycle_calls
    )


def test_contract_runner_dispatches_domain_autoresearch_steps(tmp_path: Path, monkeypatch) -> None:
    project = tmp_path
    (project / "config").mkdir()
    (project / "contracts").mkdir()
    (project / "config/models.yaml").write_text(json.dumps({"providers": {}}), encoding="utf-8")
    (project / "config/sources-registry.yaml").write_text(json.dumps({"sources": []}), encoding="utf-8")
    (project / "config/people-registry.yaml").write_text(json.dumps({"people": []}), encoding="utf-8")
    (project / "config/autoresearch-metrics.yaml").write_text(
        json.dumps({"domains": {"collector": {"metrics": []}}}),
        encoding="utf-8",
    )
    calls: list[tuple[str, int | None]] = []

    def fake_observe(conn, *, run_id: str, artifact_dir: Path, metrics_path: Path) -> dict[str, object]:
        calls.append(("observe", None))
        return {"status": "pass", "observation_count": 1}

    def fake_recommend(conn, *, run_id: str, artifact_dir: Path, metrics_path: Path, limit: int) -> dict[str, object]:
        calls.append(("recommend", limit))
        return {"status": "pass", "recommended_task_count": 1}

    def fake_propose(conn, *, run_id: str, artifact_dir: Path, limit: int) -> dict[str, object]:
        calls.append(("propose", limit))
        return {"status": "pass", "proposal_count": 1}

    def fake_plan(conn, *, run_id: str, artifact_dir: Path, limit: int) -> dict[str, object]:
        calls.append(("plan", limit))
        return {"status": "pass", "patch_plan_count": 1}

    def fake_bundle(conn, *, run_id: str, artifact_dir: Path, limit: int) -> dict[str, object]:
        calls.append(("bundle", limit))
        return {"status": "pass", "patch_bundle_count": 1}

    def fake_dispatch(
        conn,
        *,
        run_id: str,
        artifact_dir: Path,
        limit: int,
        execution_mode: str,
    ) -> dict[str, object]:
        calls.append((f"dispatch:{execution_mode}", limit))
        return {"status": "pass", "patch_execution_count": 1}

    def fake_preflight(conn, *, run_id: str, artifact_dir: Path, project_root: Path, limit: int) -> dict[str, object]:
        calls.append(("preflight", limit))
        return {"status": "pass", "inspected_count": 1, "ready_count": 1}

    def fake_prepare(
        conn,
        *,
        run_id: str,
        artifact_dir: Path,
        project_root: Path,
        limit: int,
        dry_run: bool,
    ) -> dict[str, object]:
        calls.append((f"prepare:{dry_run}", limit))
        return {"status": "pass", "candidate_patch_run_count": 1}

    def fake_evaluate(conn, *, run_id: str, artifact_dir: Path, limit: int) -> dict[str, object]:
        calls.append(("evaluate", limit))
        return {"status": "pass", "candidate_patch_evaluation_count": 1}

    def fake_execute(
        conn,
        *,
        run_id: str,
        artifact_dir: Path,
        project_root: Path,
        limit: int,
        dry_run: bool,
        allow_execution: bool,
    ) -> dict[str, object]:
        calls.append((f"execute:{dry_run}:{allow_execution}", limit))
        return {"status": "pass", "candidate_patch_execution_result_count": 1}

    monkeypatch.setattr("getinfo.pipeline.contract_runner.observe_autoresearch_metrics", fake_observe)
    monkeypatch.setattr("getinfo.pipeline.contract_runner.recommend_autoresearch_tasks", fake_recommend)
    monkeypatch.setattr("getinfo.pipeline.contract_runner.propose_autoresearch_mutations", fake_propose)
    monkeypatch.setattr("getinfo.pipeline.contract_runner.plan_autoresearch_patches", fake_plan)
    monkeypatch.setattr("getinfo.pipeline.contract_runner.bundle_autoresearch_patches", fake_bundle)
    monkeypatch.setattr("getinfo.pipeline.contract_runner.dispatch_autoresearch_patch_executions", fake_dispatch)
    monkeypatch.setattr("getinfo.pipeline.contract_runner.preflight_autoresearch_patch_executions", fake_preflight)
    monkeypatch.setattr("getinfo.pipeline.contract_runner.prepare_autoresearch_candidate_patches", fake_prepare)
    monkeypatch.setattr("getinfo.pipeline.contract_runner.evaluate_autoresearch_candidate_patches", fake_evaluate)
    monkeypatch.setattr("getinfo.pipeline.contract_runner.execute_autoresearch_candidate_patches", fake_execute)
    contract = {
        "id": "autoresearch_dispatch_test",
        "preflight": {"require_writable_artifacts": True, "forbid_enabled_providers": []},
        "steps": [
            {"id": "observe", "type": "autoresearch.observe", "metrics_path": "config/autoresearch-metrics.yaml"},
            {"id": "recommend", "type": "autoresearch.recommend", "metrics_path": "config/autoresearch-metrics.yaml", "limit": 7},
            {"id": "propose", "type": "autoresearch.propose_mutations", "limit": 3},
            {"id": "plan", "type": "autoresearch.plan_patches", "limit": 2},
            {"id": "bundle", "type": "autoresearch.bundle_patches", "limit": 2},
            {"id": "dispatch", "type": "autoresearch.dispatch_patch_executions", "limit": 2, "execution_mode": "proposal_only"},
            {"id": "preflight", "type": "autoresearch.preflight_patch_executions", "limit": 2},
            {"id": "prepare", "type": "autoresearch.prepare_candidate_patches", "limit": 2},
            {"id": "evaluate", "type": "autoresearch.evaluate_candidate_patches", "limit": 2},
            {"id": "execute", "type": "autoresearch.execute_candidate_patches", "limit": 2, "allow_execution": False},
        ],
    }
    contract_path = project / "contracts/autoresearch-dispatch-test.yaml"
    contract_path.write_text(json.dumps(contract), encoding="utf-8")

    result = run_contract(contract_path, project_root=project, dry_run=True, run_id="autoresearch_dispatch_run")
    trace = read_jsonl(Path(result["artifact_dir"]) / "trace.jsonl")

    assert result["status"] == "passed"
    assert calls == [
        ("observe", None),
        ("recommend", 7),
        ("propose", 3),
        ("plan", 2),
        ("bundle", 2),
        ("dispatch:proposal_only", 2),
        ("preflight", 2),
        ("prepare:True", 2),
        ("evaluate", 2),
        ("execute:True:False", 2),
    ]
    assert any(event.get("step_id") == "plan" and event.get("event") == "step.completed" for event in trace)
    assert any(event.get("step_id") == "bundle" and event.get("event") == "step.completed" for event in trace)
    assert any(event.get("step_id") == "dispatch" and event.get("event") == "step.completed" for event in trace)
    assert any(event.get("step_id") == "preflight" and event.get("event") == "step.completed" for event in trace)
    assert any(event.get("step_id") == "prepare" and event.get("event") == "step.completed" for event in trace)
    assert any(event.get("step_id") == "evaluate" and event.get("event") == "step.completed" for event in trace)
    assert any(event.get("step_id") == "execute" and event.get("event") == "step.completed" for event in trace)


def test_contract_runner_dispatches_source_universe_planner(tmp_path: Path, monkeypatch) -> None:
    project = tmp_path
    (project / "config").mkdir()
    (project / "contracts").mkdir()
    (project / "config/models.yaml").write_text(json.dumps({"providers": {}}), encoding="utf-8")
    (project / "config/sources-registry.yaml").write_text(json.dumps({"sources": []}), encoding="utf-8")
    (project / "config/people-registry.yaml").write_text(json.dumps({"people": []}), encoding="utf-8")
    (project / "config/source-universe.yaml").write_text(json.dumps({"domains": []}), encoding="utf-8")
    calls: dict[str, object] = {}

    def fake_source_universe(
        conn,
        *,
        run_id: str,
        artifact_dir: Path,
        config_path: Path,
        limit_per_family: int,
        domain_ids: tuple[str, ...],
        family_ids: tuple[str, ...],
        dry_run: bool,
    ) -> dict[str, object]:
        calls["run_id"] = run_id
        calls["artifact_dir"] = artifact_dir
        calls["config_path"] = config_path
        calls["limit_per_family"] = limit_per_family
        calls["domain_ids"] = domain_ids
        calls["family_ids"] = family_ids
        calls["dry_run"] = dry_run
        return {"status": "pass", "domain_count": 3, "exploration_task_count": 9}

    monkeypatch.setattr("getinfo.pipeline.contract_runner.plan_source_universe_coverage", fake_source_universe)
    contract = {
        "id": "source_universe_contract",
        "preflight": {"require_writable_artifacts": True, "forbid_enabled_providers": []},
        "steps": [
            {
                "id": "plan_world",
                "type": "source_universe.plan",
                "config_path": "config/source-universe.yaml",
                "limit_per_family": 4,
            }
        ],
    }
    contract_path = project / "contracts/source-universe-test.yaml"
    contract_path.write_text(json.dumps(contract), encoding="utf-8")

    result = run_contract(contract_path, project_root=project, dry_run=True, run_id="source_universe_run")
    trace = read_jsonl(Path(result["artifact_dir"]) / "trace.jsonl")

    assert result["status"] == "passed"
    assert calls["run_id"] == "source_universe_run"
    assert calls["limit_per_family"] == 4
    assert calls["domain_ids"] == ()
    assert calls["family_ids"] == ()
    assert calls["dry_run"] is True
    assert calls["config_path"] == project / "config/source-universe.yaml"
    assert any(
        event.get("event") == "step.completed"
        and event.get("step_id") == "plan_world"
        and event.get("result", {}).get("exploration_task_count") == 9
        for event in trace
    )


def test_contract_runner_dispatches_source_registry_curator_steps(tmp_path: Path, monkeypatch) -> None:
    project = tmp_path
    (project / "config").mkdir()
    (project / "contracts").mkdir()
    (project / "config/models.yaml").write_text(json.dumps({"providers": {}}), encoding="utf-8")
    (project / "config/sources-registry.yaml").write_text(json.dumps({"sources": []}), encoding="utf-8")
    (project / "config/people-registry.yaml").write_text(json.dumps({"people": []}), encoding="utf-8")
    calls: list[tuple[str, object, object]] = []

    def fake_smoke(**kwargs) -> dict[str, object]:
        calls.append(("smoke", kwargs["limit"], kwargs["execute"]))
        return {"status": "pass", "sourceCount": 3}

    def fake_apply(**kwargs) -> dict[str, object]:
        calls.append(("apply", kwargs["limit"], kwargs["execute"]))
        return {"status": "pass", "candidateEntryCount": 3, "applied": kwargs["execute"]}

    monkeypatch.setattr("getinfo.pipeline.contract_runner.run_source_registry_promotion_smoke", fake_smoke)
    monkeypatch.setattr("getinfo.pipeline.contract_runner.apply_source_registry_promotion", fake_apply)
    contract = {
        "id": "source_registry_curator_test",
        "preflight": {"require_writable_artifacts": True, "forbid_enabled_providers": []},
        "steps": [
            {"id": "smoke", "type": "source_registry.promotion_smoke", "limit": 7, "execute": True},
            {
                "id": "apply_preview",
                "type": "source_registry.promotion_apply",
                "limit": 5,
                "approval_note": "Automated preview only for tests.",
                "execute": True,
            },
        ],
    }
    contract_path = project / "contracts/source-registry-curator-test.yaml"
    contract_path.write_text(json.dumps(contract), encoding="utf-8")

    result = run_contract(contract_path, project_root=project, dry_run=True, run_id="source_registry_curator_run")
    trace = read_jsonl(Path(result["artifact_dir"]) / "trace.jsonl")

    assert result["status"] == "passed"
    assert calls == [("smoke", 7, False), ("apply", 5, False)]
    assert any(event.get("step_id") == "smoke" and event.get("result", {}).get("sourceCount") == 3 for event in trace)
    assert any(event.get("step_id") == "apply_preview" and event.get("result", {}).get("applied") is False for event in trace)


def test_contract_runner_dispatches_exploration_policy_path(tmp_path: Path, monkeypatch) -> None:
    project = tmp_path
    (project / "config").mkdir()
    (project / "contracts").mkdir()
    (project / "config/models.yaml").write_text(json.dumps({"providers": {}}), encoding="utf-8")
    (project / "config/sources-registry.yaml").write_text(json.dumps({"sources": []}), encoding="utf-8")
    (project / "config/people-registry.yaml").write_text(json.dumps({"people": []}), encoding="utf-8")
    (project / "config/exploration-depth-policy.yaml").write_text(json.dumps({"defaults": {}}), encoding="utf-8")
    calls: dict[str, object] = {}

    def fake_exploration_loop(
        conn,
        *,
        run_id: str,
        artifact_dir: Path,
        limit: int,
        execute_private: bool,
        max_rounds: int,
        hard_max_rounds: int | None,
        max_results_per_provider: int,
        ai_mode: str | None,
        require_queued: bool,
        policy_path: Path,
        dry_run: bool,
        generated_by: str | None = None,
        topic_ids: tuple[str, ...] | None = None,
        origin_run_id: str | None = None,
        max_wall_seconds: int | None = None,
        artifact_slug: str = "exploration",
    ) -> dict[str, object]:
        calls.update(
            {
                "run_id": run_id,
                "limit": limit,
                "execute_private": execute_private,
                "max_rounds": max_rounds,
                "hard_max_rounds": hard_max_rounds,
                "max_results_per_provider": max_results_per_provider,
                "ai_mode": ai_mode,
                "require_queued": require_queued,
                "policy_path": policy_path,
                "dry_run": dry_run,
                "generated_by": generated_by,
                "topic_ids": topic_ids,
                "origin_run_id": origin_run_id,
                "max_wall_seconds": max_wall_seconds,
                "artifact_slug": artifact_slug,
            }
        )
        return {"status": "pass", "completed": 1, "round_count": 2}

    monkeypatch.setattr("getinfo.pipeline.contract_runner.run_exploration_loop", fake_exploration_loop)
    contract = {
        "id": "exploration_policy_contract",
        "preflight": {"require_writable_artifacts": True, "forbid_enabled_providers": []},
        "steps": [
            {
                "id": "execute_policy",
                "type": "exploration.execute",
                "limit": 5,
                "execute_private": False,
                "require_queued": True,
                "max_rounds": 3,
                "hard_max_rounds": 2,
                "max_results_per_provider": 4,
                "max_wall_seconds": 123,
                "topic_ids": ["topic_agent_runtime"],
                "current_run_only": True,
                "policy_path": "config/exploration-depth-policy.yaml",
                "ai_mode": "dynamic",
            }
        ],
    }
    contract_path = project / "contracts/exploration-policy-test.yaml"
    contract_path.write_text(json.dumps(contract), encoding="utf-8")

    result = run_contract(contract_path, project_root=project, dry_run=True, run_id="exploration_policy_run")

    assert result["status"] == "passed"
    assert calls["run_id"] == "exploration_policy_run"
    assert calls["limit"] == 5
    assert calls["require_queued"] is True
    assert calls["ai_mode"] == "off"
    assert calls["policy_path"] == project / "config/exploration-depth-policy.yaml"
    assert calls["dry_run"] is True
    assert calls["generated_by"] is None
    assert calls["topic_ids"] == ("topic_agent_runtime",)
    assert calls["origin_run_id"] == "exploration_policy_run"
    assert calls["max_wall_seconds"] == 123
    assert calls["hard_max_rounds"] == 2
    assert calls["artifact_slug"] == "execute_policy"


def test_contract_runner_forces_ai_off_for_dry_run_analysis_steps(tmp_path: Path, monkeypatch) -> None:
    project = tmp_path
    (project / "config").mkdir()
    (project / "contracts").mkdir()
    (project / "config/models.yaml").write_text(json.dumps({"providers": {}}), encoding="utf-8")
    (project / "config/sources-registry.yaml").write_text(json.dumps({"sources": []}), encoding="utf-8")
    (project / "config/people-registry.yaml").write_text(json.dumps({"people": []}), encoding="utf-8")
    calls: dict[str, object] = {}

    def fake_research_expansion(conn, *, run_id: str, artifact_dir: Path, top_clusters: int, ai_mode: str | None) -> dict[str, object]:
        calls["run_id"] = run_id
        calls["top_clusters"] = top_clusters
        calls["ai_mode"] = ai_mode
        return {"status": "pass", "topic_count": 1}

    monkeypatch.setattr("getinfo.pipeline.contract_runner.run_research_expansion", fake_research_expansion)
    contract = {
        "id": "dry_run_ai_isolation_test",
        "preflight": {"require_writable_artifacts": True, "forbid_enabled_providers": []},
        "steps": [
            {
                "id": "mine_research_expansion",
                "type": "research_expansion.mine",
                "top_clusters": 3,
                "ai_mode": "dynamic",
            }
        ],
    }
    contract_path = project / "contracts/dry-run-ai-isolation-test.yaml"
    contract_path.write_text(json.dumps(contract), encoding="utf-8")

    result = run_contract(contract_path, project_root=project, dry_run=True, run_id="dry_run_ai_isolation")

    assert result["status"] == "passed"
    assert calls["run_id"] == "dry_run_ai_isolation"
    assert calls["top_clusters"] == 3
    assert calls["ai_mode"] == "off"


def test_contract_runner_preserves_dynamic_ai_mode_for_real_runs(tmp_path: Path, monkeypatch) -> None:
    project = tmp_path
    (project / "config").mkdir()
    (project / "contracts").mkdir()
    (project / "config/models.yaml").write_text(json.dumps({"providers": {}}), encoding="utf-8")
    (project / "config/sources-registry.yaml").write_text(json.dumps({"sources": []}), encoding="utf-8")
    (project / "config/people-registry.yaml").write_text(json.dumps({"people": []}), encoding="utf-8")
    calls: dict[str, object] = {}

    def fake_research_invention(conn, *, run_id: str, artifact_dir: Path, top_clusters: int, ai_mode: str | None) -> dict[str, object]:
        calls["run_id"] = run_id
        calls["top_clusters"] = top_clusters
        calls["ai_mode"] = ai_mode
        return {"status": "pass", "idea_count": 1}

    monkeypatch.setattr("getinfo.pipeline.contract_runner.run_research_invention", fake_research_invention)
    contract = {
        "id": "real_run_ai_mode_test",
        "preflight": {"require_writable_artifacts": True, "forbid_enabled_providers": []},
        "steps": [
            {
                "id": "mine_research_invention",
                "type": "research_invention.mine",
                "top_clusters": 2,
                "ai_mode": "dynamic",
            }
        ],
    }
    contract_path = project / "contracts/real-run-ai-mode-test.yaml"
    contract_path.write_text(json.dumps(contract), encoding="utf-8")

    result = run_contract(contract_path, project_root=project, dry_run=False, run_id="real_run_ai_mode")

    assert result["status"] == "passed"
    assert calls["run_id"] == "real_run_ai_mode"
    assert calls["top_clusters"] == 2
    assert calls["ai_mode"] == "dynamic"


def test_contract_runner_forwards_explicit_topic_ids_to_deep_stages(
    tmp_path: Path,
    monkeypatch,
) -> None:
    project = tmp_path
    (project / "config").mkdir()
    (project / "contracts").mkdir()
    (project / "config/models.yaml").write_text(json.dumps({"providers": {}}), encoding="utf-8")
    (project / "config/sources-registry.yaml").write_text(json.dumps({"sources": []}), encoding="utf-8")
    (project / "config/people-registry.yaml").write_text(json.dumps({"people": []}), encoding="utf-8")
    calls: dict[str, tuple[str, ...] | None] = {}

    def record(stage: str):
        def fake_stage(
            conn,
            *,
            run_id: str,
            artifact_dir: Path,
            top_clusters: int,
            ai_mode: str | None,
            topic_ids: tuple[str, ...] | None = None,
        ) -> dict[str, object]:
            calls[stage] = topic_ids
            return {"status": "pass", "topic_count": 1}

        return fake_stage

    monkeypatch.setattr("getinfo.pipeline.contract_runner.run_research_expansion", record("expansion"))
    monkeypatch.setattr("getinfo.pipeline.contract_runner.run_research_invention", record("invention"))
    monkeypatch.setattr("getinfo.pipeline.contract_runner.run_daily_heavy_analysis", record("daily"))
    contract = {
        "id": "targeted_deep_stages",
        "preflight": {"require_writable_artifacts": True, "forbid_enabled_providers": []},
        "steps": [
            {
                "id": "expand_target",
                "type": "research_expansion.mine",
                "top_clusters": 1,
                "topic_ids": ["topic_agent_runtime"],
            },
            {
                "id": "invent_target",
                "type": "research_invention.mine",
                "top_clusters": 1,
                "topic_ids": ["topic_agent_runtime"],
            },
            {
                "id": "analyze_target",
                "type": "daily_heavy.analyze",
                "top_clusters": 1,
                "topic_ids": ["topic_agent_runtime"],
            },
        ],
    }
    contract_path = project / "contracts/targeted-deep-stages.yaml"
    contract_path.write_text(json.dumps(contract), encoding="utf-8")

    result = run_contract(contract_path, project_root=project, dry_run=True, run_id="targeted_deep")

    assert result["status"] == "passed"
    assert calls == {
        "expansion": ("topic_agent_runtime",),
        "invention": ("topic_agent_runtime",),
        "daily": ("topic_agent_runtime",),
    }


def test_contract_runner_forwards_explicit_lane_ids_to_deep_stages(
    tmp_path: Path,
    monkeypatch,
) -> None:
    project = tmp_path
    (project / "config").mkdir()
    (project / "contracts").mkdir()
    (project / "config/models.yaml").write_text(json.dumps({"providers": {}}), encoding="utf-8")
    (project / "config/sources-registry.yaml").write_text(json.dumps({"sources": []}), encoding="utf-8")
    (project / "config/people-registry.yaml").write_text(json.dumps({"people": []}), encoding="utf-8")
    calls: dict[str, tuple[str, ...] | None] = {}

    def record(stage: str):
        def fake_stage(
            conn,
            *,
            run_id: str,
            artifact_dir: Path,
            top_clusters: int,
            ai_mode: str | None,
            lanes: tuple[str, ...] | None = None,
        ) -> dict[str, object]:
            calls[stage] = lanes
            return {"status": "pass", "topic_count": 1}

        return fake_stage

    monkeypatch.setattr("getinfo.pipeline.contract_runner.run_research_expansion", record("expansion"))
    monkeypatch.setattr("getinfo.pipeline.contract_runner.run_research_invention", record("invention"))
    monkeypatch.setattr("getinfo.pipeline.contract_runner.run_daily_heavy_analysis", record("daily"))
    contract = {
        "id": "targeted_deep_lanes",
        "preflight": {"require_writable_artifacts": True, "forbid_enabled_providers": []},
        "steps": [
            {
                "id": "expand_target",
                "type": "research_expansion.mine",
                "lane_ids": ["contextual_excavation_gate_agent", "exploration_planner_agent"],
            },
            {
                "id": "invent_target",
                "type": "research_invention.mine",
                "lane_ids": ["experiment_designer_agent", "scientific_skeptic_agent"],
            },
            {
                "id": "analyze_target",
                "type": "daily_heavy.analyze",
                "lane_ids": ["skeptical_qa_agent", "synthesis_forecast_agent"],
            },
        ],
    }
    contract_path = project / "contracts/targeted-deep-lanes.yaml"
    contract_path.write_text(json.dumps(contract), encoding="utf-8")

    result = run_contract(contract_path, project_root=project, dry_run=True, run_id="targeted_deep_lanes")

    assert result["status"] == "passed"
    assert calls == {
        "expansion": ("contextual_excavation_gate_agent", "exploration_planner_agent"),
        "invention": ("experiment_designer_agent", "scientific_skeptic_agent"),
        "daily": ("skeptical_qa_agent", "synthesis_forecast_agent"),
    }


def test_contract_runner_dispatches_research_institute_loop(tmp_path: Path, monkeypatch) -> None:
    project = tmp_path
    (project / "config").mkdir()
    (project / "contracts").mkdir()
    (project / "config/models.yaml").write_text(json.dumps({"providers": {}}), encoding="utf-8")
    (project / "config/sources-registry.yaml").write_text(json.dumps({"sources": []}), encoding="utf-8")
    (project / "config/people-registry.yaml").write_text(json.dumps({"people": []}), encoding="utf-8")
    calls: dict[str, object] = {}

    def fake_institute_loop(conn, *, run_id: str, artifact_dir: Path, topic_limit: int, min_portfolio_score: float) -> dict[str, object]:
        calls["run_id"] = run_id
        calls["artifact_dir"] = artifact_dir
        calls["topic_limit"] = topic_limit
        calls["min_portfolio_score"] = min_portfolio_score
        return {"status": "pass", "portfolio_item_count": 1, "action_count": 1}

    monkeypatch.setattr("getinfo.pipeline.contract_runner.run_research_institute_loop", fake_institute_loop)
    contract = {
        "id": "research_institute_dispatch_test",
        "preflight": {
            "require_writable_artifacts": True,
            "forbid_enabled_providers": [],
            "require_codex_auth": False,
        },
        "steps": [{"id": "compile_institute_portfolio", "type": "research_institute.loop", "topic_limit": 6, "min_portfolio_score": 35}],
    }
    contract_path = project / "contracts/research-institute-dispatch-test.yaml"
    contract_path.write_text(json.dumps(contract), encoding="utf-8")

    result = run_contract(contract_path, project_root=project, dry_run=True, run_id="research_institute_dispatch_run")
    trace = read_jsonl(Path(result["artifact_dir"]) / "trace.jsonl")

    assert result["status"] == "passed"
    assert calls["run_id"] == "research_institute_dispatch_run"
    assert calls["topic_limit"] == 6
    assert calls["min_portfolio_score"] == 35.0
    assert any(
        event.get("event") == "step.completed"
        and event.get("step_id") == "compile_institute_portfolio"
        and event.get("result", {}).get("portfolio_item_count") == 1
        for event in trace
    )


def test_contract_runner_dispatches_recursive_research_actions(tmp_path: Path, monkeypatch) -> None:
    project = tmp_path
    (project / "config").mkdir()
    (project / "contracts").mkdir()
    (project / "config/models.yaml").write_text(json.dumps({"providers": {}}), encoding="utf-8")
    (project / "config/sources-registry.yaml").write_text(json.dumps({"sources": []}), encoding="utf-8")
    (project / "config/people-registry.yaml").write_text(json.dumps({"people": []}), encoding="utf-8")
    calls: dict[str, object] = {}

    def fake_action_loop(
        conn,
        *,
        run_id: str,
        artifact_dir: Path,
        topic_limit: int,
        action_limit: int,
        max_rounds: int,
        ai_mode: str | None,
    ) -> dict[str, object]:
        calls.update(
            run_id=run_id,
            artifact_dir=artifact_dir,
            topic_limit=topic_limit,
            action_limit=action_limit,
            max_rounds=max_rounds,
            ai_mode=ai_mode,
        )
        return {"status": "pass", "completed_action_count": 3, "recursive_action_count": 1}

    monkeypatch.setattr("getinfo.pipeline.contract_runner.run_research_action_loop", fake_action_loop)
    contract = {
        "id": "research_action_dispatch_test",
        "preflight": {"require_writable_artifacts": True, "forbid_enabled_providers": []},
        "steps": [
            {
                "id": "execute_research_actions",
                "type": "research_actions.execute",
                "topic_limit": 4,
                "action_limit": 12,
                "max_rounds": 3,
                "ai_mode": "dynamic",
            }
        ],
    }
    contract_path = project / "contracts/research-action-dispatch-test.yaml"
    contract_path.write_text(json.dumps(contract), encoding="utf-8")

    result = run_contract(contract_path, project_root=project, dry_run=False, run_id="research_action_run")

    assert result["status"] == "passed"
    assert calls["run_id"] == "research_action_run"
    assert calls["topic_limit"] == 4
    assert calls["action_limit"] == 12
    assert calls["max_rounds"] == 3
    assert calls["ai_mode"] == "dynamic"


def test_contract_runner_dispatches_golden_dossier_finalizer(tmp_path: Path, monkeypatch) -> None:
    project = tmp_path
    (project / "config").mkdir()
    (project / "contracts").mkdir()
    (project / "config/models.yaml").write_text(json.dumps({"providers": {}}), encoding="utf-8")
    (project / "config/sources-registry.yaml").write_text(json.dumps({"sources": []}), encoding="utf-8")
    (project / "config/people-registry.yaml").write_text(json.dumps({"people": []}), encoding="utf-8")
    (project / "config/golden-dossiers.yaml").write_text(
        json.dumps({"schemaVersion": 1, "defaults": {}, "cases": []}),
        encoding="utf-8",
    )
    calls: dict[str, object] = {}

    def fake_finalizer(
        conn,
        *,
        run_id: str,
        case_id: str,
        dossier_id: str,
        artifact_dir: Path,
        config_path: Path,
        formal_revision_executor=None,
    ) -> dict[str, object]:
        calls.update(
            run_id=run_id,
            case_id=case_id,
            dossier_id=dossier_id,
            artifact_dir=artifact_dir,
            config_path=config_path,
        )
        return {"status": "blocked", "evaluation": {"blockers": ["formal_review_rounds_below_2"]}}

    monkeypatch.setattr("getinfo.pipeline.contract_runner.finalize_golden_dossier_run", fake_finalizer)
    contract = {
        "id": "golden_finalize_dispatch_test",
        "preflight": {"require_writable_artifacts": True, "forbid_enabled_providers": []},
        "steps": [
            {
                "id": "finalize_golden_dossier",
                "type": "golden_dossier.finalize",
                "case_id": "kernel_design_autoresearch",
                "dossier_id": "dossier_live",
                "config_path": "config/golden-dossiers.yaml",
            }
        ],
    }
    contract_path = project / "contracts/golden-finalize-dispatch-test.yaml"
    contract_path.write_text(json.dumps(contract), encoding="utf-8")

    result = run_contract(
        contract_path,
        project_root=project,
        dry_run=False,
        run_id="golden_live_run",
    )

    assert result["status"] == "blocked_quality_gate"
    assert calls == {
        "run_id": "golden_live_run",
        "case_id": "kernel_design_autoresearch",
        "dossier_id": "dossier_live",
        "artifact_dir": Path(result["artifact_dir"]) / "golden-dossier",
        "config_path": project / "config/golden-dossiers.yaml",
    }


def test_contract_runner_syncs_topic_and_resolves_dossier_for_golden_finalizer(
    tmp_path: Path,
    monkeypatch,
) -> None:
    project = tmp_path
    (project / "config").mkdir()
    (project / "contracts").mkdir()
    (project / "config/models.yaml").write_text(json.dumps({"providers": {}}), encoding="utf-8")
    (project / "config/sources-registry.yaml").write_text(json.dumps({"sources": []}), encoding="utf-8")
    (project / "config/people-registry.yaml").write_text(json.dumps({"people": []}), encoding="utf-8")
    (project / "config/golden-dossiers.yaml").write_text(
        json.dumps({"schemaVersion": 1, "defaults": {}, "cases": []}),
        encoding="utf-8",
    )
    calls: dict[str, object] = {}

    def fake_sync(
        conn,
        *,
        topic_id: str,
        run_id: str,
        golden_case_id: str | None = None,
    ) -> dict[str, object]:
        calls["sync"] = {
            "topic_id": topic_id,
            "run_id": run_id,
            "golden_case_id": golden_case_id,
        }
        return {
            "status": "pass",
            "topic_id": topic_id,
            "dossier_id": "dossier_from_topic",
            "snapshot_sha256": "snapshot-sha",
        }

    def fake_finalizer(conn, **kwargs) -> dict[str, object]:
        calls["finalizer"] = kwargs
        return {"status": "pass", "evaluation": {"blockers": []}}

    monkeypatch.setattr("getinfo.pipeline.contract_runner.sync_topic_to_dossier", fake_sync)
    monkeypatch.setattr("getinfo.pipeline.contract_runner.finalize_golden_dossier_run", fake_finalizer)
    contract = {
        "id": "golden_topic_sync_dispatch_test",
        "preflight": {"require_writable_artifacts": True, "forbid_enabled_providers": []},
        "steps": [
            {
                "id": "sync_dossier",
                "type": "dossier.sync_topic",
                "topic_id": "topic_autoresearch",
                "golden_case_id": "kernel_design_autoresearch",
            },
            {
                "id": "finalize_golden_dossier",
                "type": "golden_dossier.finalize",
                "case_id": "kernel_design_autoresearch",
                "dossier_topic_id": "topic_autoresearch",
            },
        ],
    }
    contract_path = project / "contracts/golden-topic-sync-dispatch-test.yaml"
    contract_path.write_text(json.dumps(contract), encoding="utf-8")

    result = run_contract(
        contract_path,
        project_root=project,
        dry_run=False,
        run_id="golden_topic_run",
    )

    assert result["status"] == "passed"
    assert calls["sync"] == {
        "topic_id": "topic_autoresearch",
        "run_id": "golden_topic_run",
        "golden_case_id": "kernel_design_autoresearch",
    }
    assert calls["finalizer"]["dossier_id"] == "dossier_from_topic"


def test_contract_runner_dry_run_plans_dossier_sync_and_finalizer_without_state(
    tmp_path: Path,
    monkeypatch,
) -> None:
    project = tmp_path
    (project / "config").mkdir()
    (project / "contracts").mkdir()
    (project / "config/models.yaml").write_text(
        json.dumps({"providers": {}}), encoding="utf-8"
    )
    (project / "config/sources-registry.yaml").write_text(
        json.dumps({"sources": []}), encoding="utf-8"
    )
    (project / "config/people-registry.yaml").write_text(
        json.dumps({"people": []}), encoding="utf-8"
    )

    def fail_if_called(*args, **kwargs):
        raise AssertionError("dry-run must not require persisted dossier state")

    monkeypatch.setattr(
        "getinfo.pipeline.contract_runner.sync_topic_to_dossier", fail_if_called
    )
    monkeypatch.setattr(
        "getinfo.pipeline.contract_runner.finalize_golden_dossier_run", fail_if_called
    )
    contract = {
        "id": "golden_topic_dry_run_test",
        "preflight": {
            "require_writable_artifacts": True,
            "forbid_enabled_providers": [],
        },
        "steps": [
            {
                "id": "sync_dossier",
                "type": "dossier.sync_topic",
                "topic_id": "topic_autoresearch",
                "golden_case_id": "kernel_design_autoresearch",
            },
            {
                "id": "finalize_golden_dossier",
                "type": "golden_dossier.finalize",
                "case_id": "kernel_design_autoresearch",
                "dossier_topic_id": "topic_autoresearch",
            },
        ],
    }
    contract_path = project / "contracts/golden-topic-dry-run-test.yaml"
    contract_path.write_text(json.dumps(contract), encoding="utf-8")

    result = run_contract(
        contract_path,
        project_root=project,
        dry_run=True,
        run_id="golden_topic_dry_run",
    )

    assert result["status"] == "passed"
    trace = (Path(result["artifact_dir"]) / "trace.jsonl").read_text(encoding="utf-8")
    assert '\"dossier_id\": \"planned:topic_autoresearch\"' in trace
    assert trace.count('\"status\": \"planned\"') >= 2


def test_contract_runner_dispatches_expert_corpus_activation_with_runtime_profile(tmp_path: Path, monkeypatch) -> None:
    project = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    (project / "config").mkdir(parents=True)
    (project / "contracts").mkdir()
    (project / "config/models.yaml").write_text(json.dumps({"providers": {}}), encoding="utf-8")
    (project / "config/sources-registry.yaml").write_text(json.dumps({"sources": []}), encoding="utf-8")
    (project / "config/people-registry.yaml").write_text(json.dumps({"people": []}), encoding="utf-8")
    contract = {
        "id": "expert_corpus_activation_dispatch_test",
        "preflight": {
            "require_writable_artifacts": True,
            "forbid_enabled_providers": [],
            "require_codex_auth": False,
        },
        "steps": [{"id": "activate_expert_lens_corpus", "type": "expert_corpus.activate"}],
    }
    contract_path = project / "contracts/expert-corpus-activation-dispatch-test.yaml"
    contract_path.write_text(json.dumps(contract), encoding="utf-8")
    monkeypatch.setenv("GETINFO_RUNTIME_PROFILE", "portable_pc")
    monkeypatch.setenv("GETINFO_HOME", str(runtime))
    calls: dict[str, object] = {}

    def fake_activation(
        *,
        repo_root: Path,
        profile_name: str | None,
        timestamp: str,
        run_id: str,
        lens_ids: list[str] | None = None,
        connection: sqlite3.Connection | None = None,
    ) -> dict[str, object]:
        calls["repo_root"] = repo_root
        calls["profile_name"] = profile_name
        calls["timestamp"] = timestamp
        calls["run_id"] = run_id
        calls["lens_ids"] = lens_ids
        calls["connection"] = connection
        return {"status": "pass", "summary": {"profileCount": 8}}

    monkeypatch.setattr("getinfo.pipeline.contract_runner.run_expert_corpus_activation", fake_activation)

    result = run_contract(
        contract_path,
        project_root=project,
        dry_run=True,
        run_id="expert_corpus_activation_dispatch_run",
    )
    trace = read_jsonl(Path(result["artifact_dir"]) / "trace.jsonl")

    assert result["status"] == "passed"
    assert calls["repo_root"] == project
    assert calls["profile_name"] == "portable_pc"
    assert calls["run_id"] == "expert_corpus_activation_dispatch_run"
    assert calls["lens_ids"] is None
    assert isinstance(calls["connection"], sqlite3.Connection)
    assert any(
        event.get("event") == "step.completed"
        and event.get("step_id") == "activate_expert_lens_corpus"
        and event.get("result", {}).get("summary", {}).get("profileCount") == 8
        for event in trace
    )


def test_source_coverage_contract_step_writes_e2e_summary_artifact(tmp_path: Path) -> None:
    project = tmp_path / "repo"
    (project / "config").mkdir(parents=True)
    (project / "contracts").mkdir()
    (project / "config/models.yaml").write_text(json.dumps({"providers": {}}), encoding="utf-8")
    (project / "config/people-registry.yaml").write_text(json.dumps({"people": []}), encoding="utf-8")
    (project / "config/sources-registry.yaml").write_text(
        json.dumps(
            {
                "sources": [
                    {
                        "id": "src_test_hn",
                        "name": "Test HN",
                        "type": "community_forum",
                        "platform": "hacker_news",
                        "status": "probation",
                        "tier": 2,
                        "collector": "hn_algolia",
                        "raw": {"query": "AI agents"},
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    contract = {
        "id": "source_coverage_e2e",
        "preflight": {"require_writable_artifacts": True, "forbid_enabled_providers": []},
        "steps": [
            {
                "id": "scan_source_coverage",
                "type": "collector.source_coverage",
                "source_types": ["community_forum", "official_blog"],
                "source_ids": ["src_test_hn"],
                "limit_per_source": 2,
            }
        ],
    }
    contract_path = project / "contracts/source-coverage-e2e.yaml"
    contract_path.write_text(json.dumps(contract), encoding="utf-8")

    result = run_contract(contract_path, project_root=project, dry_run=True, run_id="source_coverage_e2e_run")

    artifact_dir = Path(result["artifact_dir"])
    summary_path = artifact_dir / "source-coverage.json"
    assert result["status"] == "passed"
    assert summary_path.exists()
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    assert summary["status"] == "pass"
    assert summary["collector"] == "source_coverage"
    assert summary["run_id"] == "source_coverage_e2e_run"
    assert summary["dry_run"] is True
    assert summary["source_count"] == 1
    assert summary["source_ids"] == ["src_test_hn"]
    assert summary["source_type_count"] == 1
    assert summary["event_count"] == 0
    assert summary["event_source_count"] == 0
    assert summary["failed_source_count"] == 0
    assert summary["source_types"] == ["community_forum", "official_blog"]


def test_public_source_coverage_contract_is_real_collection_entrypoint() -> None:
    project = Path.cwd()
    contract_path = project / "contracts/public-source-coverage.yaml"
    contract = json.loads(contract_path.read_text(encoding="utf-8"))

    assert contract["id"] == "public_source_coverage"
    assert contract["preflight"]["require_codex_auth"] is False
    assert contract["steps"][0] == {
        "id": "plan_source_universe_coverage",
        "type": "source_universe.plan",
        "config_path": "config/source-universe.yaml",
        "limit_per_family": 3,
    }
    expected_source_types = [
        "blog_post",
        "community_search",
        "developer_qna",
        "github_discussions",
        "github_profile",
        "github_repo",
        "developer_events",
        "developer_platform",
        "university_lab_news",
        "official_blog",
        "official_changelog",
        "official_docs",
        "official_lab_profile",
        "research_page",
        "paper_index",
        "paper_author_watch",
        "finance_policy",
        "prediction_market",
        "personal_blog",
        "personal_homepage",
        "community_forum",
        "research_seminar",
        "jobs_page",
    ]
    assert contract["steps"][1:] == [
        {
            "id": "sweep_due_public_sources",
            "type": "source_dispatch.coverage_sweep",
            "source_types": expected_source_types,
                "max_batches": 20,
            "max_sources": 24,
            "max_requests": 80,
            "max_wall_seconds": 300,
            "max_per_host": 2,
            "max_bytes": 67108864,
            "lease_seconds": 900,
            "limit_per_source": 2,
        },
        {
            "id": "build_source_coverage_candidates",
            "type": "candidate_queue.build",
            "source_types": expected_source_types,
            "candidate_types": ["event"],
        },
        {
            "id": "score_source_coverage_candidates",
            "type": "ranker.score",
            "limit": 300,
            "candidate_types": ["event"],
        },
    ]


def test_production_coverage_canary_targets_heterogeneous_primary_sources() -> None:
    contract = json.loads(
        Path("contracts/production-coverage-canary.yaml").read_text(encoding="utf-8")
    )
    steps = {step["id"]: step for step in contract["steps"]}
    source_ids = [
        "src_openai_news",
        "src_anthropic_news",
        "src_google_deepmind_blog",
        "src_mit_csail_news",
        "src_fai_seminar",
        "src_github_changelog",
        "src_cloudflare_blog",
        "src_hn_algolia",
        "src_openai_careers",
        "src_anthropic_careers",
        "src_google_deepmind_careers",
        "src_github_student_developer_pack",
    ]
    transport_source_ids = [
        "src_openai_release_notes",
        "src_kaiming_he_papers",
        "src_lecun_homepage",
        "src_karpathy_github",
        "src_karpathy_github_autoresearch",
        "src_microsoft_autogen",
        "src_microsoft_semantic_kernel",
        "src_openai_agents_sdk_github",
        "src_openai_evals",
    ]

    assert contract["id"] == "production_coverage_canary"
    assert contract["preflight"]["require_storage_guard"] is True
    projection = contract["runtime_state"]["import_projection"]
    assert "active_topic_limit" not in projection
    assert "queued_exploration_topic_limit" not in projection
    assert "experiment_topic_limit" not in projection
    assert projection["source_ids"] == [
        *source_ids,
        *transport_source_ids,
        "src_arxiv_cs_ai",
        "src_arxiv_cs_lg",
    ]
    assert "source_types" not in projection
    assert steps["scan_heterogeneous_primary_sources"]["source_ids"] == source_ids
    assert steps["scan_heterogeneous_primary_sources"]["limit_per_source"] == 2
    assert steps["scan_primary_paper_indexes"]["source_ids"] == [
        "src_arxiv_cs_ai",
        "src_arxiv_cs_lg",
    ]
    assert steps["ground_canary_documents"]["type"] == "document_grounding.ensure"
    assert steps["assign_canary_topics"]["source_ids"] == [
        *source_ids,
        *transport_source_ids,
        "src_arxiv_cs_ai",
        "src_arxiv_cs_lg",
    ]
    assert steps["summarize_canary_source_health"]["type"] == "source_health.summary"


def test_production_coverage_canary_exercises_repaired_source_transports() -> None:
    contract = json.loads(
        Path("contracts/production-coverage-canary.yaml").read_text(encoding="utf-8")
    )
    steps = {step["id"]: step for step in contract["steps"]}
    transport_source_ids = [
        "src_openai_release_notes",
        "src_kaiming_he_papers",
        "src_lecun_homepage",
        "src_karpathy_github",
        "src_karpathy_github_autoresearch",
        "src_microsoft_autogen",
        "src_microsoft_semantic_kernel",
        "src_openai_agents_sdk_github",
        "src_openai_evals",
    ]

    assert steps["scan_repaired_source_transports"] == {
        "id": "scan_repaired_source_transports",
        "type": "collector.source_coverage",
        "source_ids": transport_source_ids,
        "limit_per_source": 2,
    }
    projection = contract["runtime_state"]["import_projection"]
    assert all(source_id in projection["source_ids"] for source_id in transport_source_ids)


def test_source_registry_curator_contract_is_preview_only() -> None:
    contract = json.loads(Path("contracts/source-registry-curator.yaml").read_text(encoding="utf-8"))
    steps = {step["id"]: step for step in contract["steps"]}

    assert contract["id"] == "source_registry_curator"
    assert contract["preflight"]["require_codex_auth"] is False
    assert steps["smoke_latest_source_registry_promotion"]["type"] == "source_registry.promotion_smoke"
    assert steps["smoke_latest_source_registry_promotion"]["execute"] is False
    assert steps["preview_latest_source_registry_promotion_apply"]["type"] == "source_registry.promotion_apply"
    assert steps["preview_latest_source_registry_promotion_apply"]["execute"] is False
    assert "human approval" in steps["preview_latest_source_registry_promotion_apply"]["approval_note"].lower()


def test_research_institute_cycle_prioritizes_source_universe_activation() -> None:
    contract = json.loads(Path("contracts/research-institute-cycle.yaml").read_text(encoding="utf-8"))
    steps = {step["id"]: step for step in contract["steps"]}

    assert steps["activate_expert_lens_corpus"] == {
        "id": "activate_expert_lens_corpus",
        "type": "expert_corpus.activate",
    }
    assert steps["execute_expert_corpus_backfill"]["generated_by"] == "expert_corpus.activate"
    assert steps["execute_expert_corpus_backfill"]["require_queued"] is True
    assert steps["execute_expert_corpus_backfill"]["max_wall_seconds"] >= 120
    assert steps["schedule_public_exploration_backlog"] == {
        "id": "schedule_public_exploration_backlog",
        "type": "exploration.schedule",
        "limit": 40,
        "budget_points": 14,
        "execute_private": False,
        "generated_by": "source_universe.plan",
    }
    assert steps["execute_public_exploration_tasks"]["generated_by"] == "source_universe.plan"
    assert steps["execute_public_exploration_tasks"]["max_wall_seconds"] >= 240
    assert steps["schedule_neuron_source_gap_expansion"] == {
        "id": "schedule_neuron_source_gap_expansion",
        "type": "exploration.schedule",
        "limit": 20,
        "budget_points": 12,
        "execute_private": False,
        "generated_by": "information_neurons.source_coverage_gap",
    }
    assert steps["execute_neuron_source_gap_expansion"]["generated_by"] == "information_neurons.source_coverage_gap"
    assert steps["execute_neuron_source_gap_expansion"]["require_queued"] is True
    assert steps["execute_neuron_source_gap_expansion"]["max_wall_seconds"] >= 180
    assert steps["ground_neuron_source_gap_evidence"]["type"] == "document_grounding.ensure"
    assert steps["refresh_topics_after_neuron_source_gap"]["type"] == "topic.assign_backfill"
    assert steps["execute_research_actions"] == {
        "id": "execute_research_actions",
        "type": "research_actions.execute",
        "topic_limit": 6,
        "action_limit": 24,
        "max_rounds": 3,
        "ai_mode": "dynamic",
    }
def test_source_health_summary_step_writes_weekly_report(tmp_path: Path) -> None:
    project = tmp_path / "repo"
    (project / "config").mkdir(parents=True)
    (project / "contracts").mkdir()
    (project / "config/models.yaml").write_text(json.dumps({"providers": {}}), encoding="utf-8")
    (project / "config/people-registry.yaml").write_text(json.dumps({"people": []}), encoding="utf-8")
    (project / "config/sources-registry.yaml").write_text(
        json.dumps(
            {
                "sources": [
                    {
                        "id": "src_stable_lab",
                        "name": "Stable Lab",
                        "type": "official_blog",
                        "platform": "web",
                        "status": "active",
                        "tier": 1,
                        "collector": "official_page",
                    },
                    {
                        "id": "src_noisy_forum",
                        "name": "Noisy Forum",
                        "type": "community_forum",
                        "platform": "forum",
                        "status": "probation",
                        "tier": 2,
                        "collector": "forum_scan",
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    contract = {
        "id": "source_health_summary_test",
        "preflight": {"require_writable_artifacts": True, "forbid_enabled_providers": []},
        "steps": [{"id": "source_health_summary", "type": "source_health.summary"}],
    }
    contract_path = project / "contracts/source-health-summary.yaml"
    contract_path.write_text(json.dumps(contract), encoding="utf-8")

    result = run_contract(contract_path, project_root=project, dry_run=True, run_id="source_health_summary_run")

    artifact_dir = Path(result["artifact_dir"])
    with sqlite3.connect(artifact_dir / "run.sqlite") as conn:
        conn.execute(
            """
            INSERT INTO source_health
              (source_id, success_count, failure_count, last_status, last_run_id, updated_at)
            VALUES
              ('src_stable_lab', 9, 1, 'pass', 'r1', '2026-06-13T00:00:00Z'),
              ('src_noisy_forum', 1, 4, 'fail', 'r2', '2026-06-13T00:00:00Z')
            ON CONFLICT(source_id) DO UPDATE SET
              success_count=excluded.success_count,
              failure_count=excluded.failure_count,
              last_status=excluded.last_status,
              last_run_id=excluded.last_run_id,
              updated_at=excluded.updated_at
            """
        )
        conn.commit()

    result = run_contract(contract_path, project_root=project, dry_run=True, run_id="source_health_summary_run_with_data")
    artifact_dir = Path(result["artifact_dir"])
    trace = read_jsonl(artifact_dir / "trace.jsonl")
    step = next(event for event in trace if event.get("step_id") == "source_health_summary" and event["event"] == "step.completed")
    report_path = Path(step["result"]["report_path"])

    assert result["status"] == "passed"
    assert report_path.exists()
    assert report_path.name.startswith("source-health-summary")
    assert report_path.parent == Path(
        os.environ["GETINFO_TEST_ROOT"]
    ) / "artifacts" / "reports" / artifact_dir.parent.name
    text = report_path.read_text(encoding="utf-8")
    assert "# Source Health Summary" in text
    assert "Stable Lab" in text
    assert "Noisy Forum" in text
    assert "Promotion Candidates" in text
    assert "Degrade / Pause Candidates" in text
    assert step["result"]["source_count"] == 2


def test_vps_public_profile_skips_private_personal_feed_import(tmp_path: Path, monkeypatch) -> None:
    project = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    (project / "config").mkdir(parents=True)
    (project / "contracts").mkdir()
    (project / "config/models.yaml").write_text(json.dumps({"providers": {}}), encoding="utf-8")
    (project / "config/sources-registry.yaml").write_text(
        json.dumps(
            {
                "sources": [
                    {
                        "id": "src_zhihu_collection_747285069",
                        "name": "Zhihu Collection",
                        "type": "personal_collection",
                        "platform": "zhihu",
                        "status": "probation",
                        "tier": 2,
                        "collector": "logged_in_browser_snapshot",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    (project / "config/people-registry.yaml").write_text(json.dumps({"people": []}), encoding="utf-8")
    contract = {
        "id": "vps_public_private_skip",
        "preflight": {
            "require_writable_artifacts": True,
            "forbid_enabled_providers": [],
            "require_codex_auth": False,
        },
        "steps": [
            {
                "id": "private_feeds",
                "type": "collector.personal_feeds",
                "db_path": "artifacts/personal-feeds/personal-feeds.sqlite",
                "source_ids": ["src_zhihu_collection_747285069"],
            }
        ],
    }
    contract_path = project / "contracts/vps-public-private-skip.yaml"
    contract_path.write_text(json.dumps(contract), encoding="utf-8")
    monkeypatch.setenv("GETINFO_RUNTIME_PROFILE", "vps_public")
    monkeypatch.setenv("GETINFO_HOME", str(runtime))

    result = run_contract(contract_path, project_root=project, dry_run=False, run_id="vps_public_skip")
    trace = read_jsonl(Path(result["artifact_dir"]) / "trace.jsonl")

    assert result["status"] == "passed"
    assert any(
        event.get("event") == "step.completed"
        and event.get("step_id") == "private_feeds"
        and event.get("result", {}).get("status") == "skipped_runtime_profile"
        and event.get("result", {}).get("reason") == "private_browser_sources_disabled"
        for event in trace
    )


def test_contract_runner_skips_steps_missing_runtime_capability(tmp_path: Path, monkeypatch) -> None:
    project = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    (project / "config").mkdir(parents=True)
    (project / "contracts").mkdir()
    (project / "config/models.yaml").write_text(json.dumps({"providers": {}}), encoding="utf-8")
    (project / "config/sources-registry.yaml").write_text(json.dumps({"sources": []}), encoding="utf-8")
    (project / "config/people-registry.yaml").write_text(json.dumps({"people": []}), encoding="utf-8")
    contract = {
        "id": "runtime_capability_gate",
        "preflight": {
            "require_writable_artifacts": True,
            "forbid_enabled_providers": [],
            "require_codex_auth": False,
        },
        "steps": [
            {
                "id": "private_exploration",
                "type": "exploration.execute",
                "execute_private": True,
                "requires_capabilities": ["private_browser_sources"],
            },
            {"id": "public_noop", "type": "collector.noop", "source_id": "src_public"},
        ],
    }
    contract_path = project / "contracts/runtime-capability-gate.yaml"
    contract_path.write_text(json.dumps(contract), encoding="utf-8")

    def fail_if_called(*args, **kwargs):
        raise AssertionError("private exploration should be skipped by runtime capability gate")

    monkeypatch.setattr("getinfo.pipeline.contract_runner.run_exploration_loop", fail_if_called)
    monkeypatch.setenv("GETINFO_RUNTIME_PROFILE", "vps_public")
    monkeypatch.setenv("GETINFO_HOME", str(runtime))

    result = run_contract(contract_path, project_root=project, dry_run=False, run_id="runtime_gate_test")
    trace = read_jsonl(Path(result["artifact_dir"]) / "trace.jsonl")

    assert result["status"] == "passed"
    assert any(
        event.get("event") == "step.completed"
        and event.get("step_id") == "private_exploration"
        and event.get("result", {}).get("status") == "skipped_runtime_profile"
        and event.get("result", {}).get("reason") == "missing_runtime_capability"
        and event.get("result", {}).get("missing_capabilities") == ["private_browser_sources"]
        for event in trace
    )
    assert any(
        event.get("event") == "step.completed"
        and event.get("step_id") == "public_noop"
        and event.get("result", {}).get("status") == "pass"
        for event in trace
    )


def test_contract_runner_syncs_runtime_state_backlog_across_capsules(tmp_path: Path, monkeypatch) -> None:
    project = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    runtime_state_db = runtime / "data" / "runtime.sqlite"
    (project / "config").mkdir(parents=True)
    (project / "contracts").mkdir()
    (project / "config/models.yaml").write_text(json.dumps({"providers": {}}), encoding="utf-8")
    (project / "config/sources-registry.yaml").write_text(json.dumps({"sources": []}), encoding="utf-8")
    (project / "config/people-registry.yaml").write_text(json.dumps({"people": []}), encoding="utf-8")
    init_sqlite(runtime_state_db)
    with sqlite3.connect(runtime_state_db) as conn:
        conn.execute(
            """
            INSERT INTO exploration_tasks
              (id, topic_id, task_type, status, priority, privacy_scope, query, rationale, task_json, created_at, updated_at)
            VALUES
              ('task_runtime_backlog', 'topic_runtime', 'paper_lineage_search', 'candidate', 'p0', 'public',
               'runtime state paper lineage query', 'prove state continuity', '{"seed":"runtime"}', '2026-06-11T00:00:00Z', '2026-06-11T00:00:00Z')
            """
        )
        conn.commit()
    contract = {
        "id": "runtime_state_backlog",
        "preflight": {
            "require_writable_artifacts": True,
            "forbid_enabled_providers": [],
            "require_codex_auth": False,
        },
        "steps": [
            {
                "id": "schedule_backlog",
                "type": "exploration.schedule",
                "limit": 5,
                "budget_points": 5,
                "execute_private": False,
            }
        ],
    }
    contract_path = project / "contracts/runtime-state-backlog.yaml"
    contract_path.write_text(json.dumps(contract), encoding="utf-8")
    monkeypatch.setenv("GETINFO_RUNTIME_PROFILE", "vps_public")
    monkeypatch.setenv("GETINFO_HOME", str(runtime))
    monkeypatch.setenv("GETINFO_RUNTIME_STATE_DB", str(runtime_state_db))

    result = run_contract(contract_path, project_root=project, dry_run=False, run_id="runtime_state_run")

    assert result["status"] == "passed"
    with sqlite3.connect(runtime_state_db) as conn:
        status = conn.execute(
            "SELECT status FROM exploration_tasks WHERE id='task_runtime_backlog'"
        ).fetchone()[0]
    assert status == "queued"
    with sqlite3.connect(Path(result["artifact_dir"]) / "run.sqlite") as conn:
        capsule_status = conn.execute(
            "SELECT status FROM exploration_tasks WHERE id='task_runtime_backlog'"
        ).fetchone()[0]
    assert capsule_status == "queued"


def test_contract_runner_dry_run_does_not_clone_or_mutate_runtime_state(
    tmp_path: Path,
    monkeypatch,
) -> None:
    project = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    contract_path = _write_minimal_contract_project(
        project,
        contract={
            "id": "dry_run_state_isolation",
            "preflight": {
                "require_writable_artifacts": True,
                "forbid_enabled_providers": [],
                "require_codex_auth": False,
            },
            "steps": [],
        },
    )
    context = RuntimeContext.for_test(runtime, repo_root=project)
    state_calls: list[str] = []
    monkeypatch.setattr(
        "getinfo.pipeline.contract_runner.import_runtime_state_to_capsule",
        lambda **kwargs: state_calls.append("import"),
    )
    monkeypatch.setattr(
        "getinfo.pipeline.contract_runner.export_capsule_to_runtime_state",
        lambda **kwargs: state_calls.append("export"),
    )

    result = run_contract(
        contract_path,
        project_root=project,
        dry_run=True,
        run_id="dry_run_state_isolation",
        runtime_context=context,
    )

    trace = read_jsonl(Path(result["artifact_dir"]) / "trace.jsonl")
    assert result["status"] == "passed"
    assert state_calls == []
    assert any(
        event.get("event") == "runtime_state.import_skipped"
        and event.get("reason") == "dry_run"
        for event in trace
    )
    assert any(
        event.get("event") == "runtime_state.export_skipped"
        and event.get("reason") == "dry_run"
        for event in trace
    )
    assert trace[-1]["event"] == "run.finished"


def test_contract_runner_passes_explicit_projection_to_runtime_state_import(
    tmp_path: Path,
    monkeypatch,
) -> None:
    project = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    projection = {
        "mode": "projected",
        "topic_ids": ["topic_focus"],
        "source_ids": ["src_focus"],
        "lens_ids": ["lens_focus"],
    }
    contract_path = _write_minimal_contract_project(
        project,
        contract={
            "id": "projected_runtime_state",
            "runtime_state": {"import_projection": projection},
            "preflight": {
                "require_writable_artifacts": True,
                "forbid_enabled_providers": [],
                "require_codex_auth": False,
            },
            "steps": [],
        },
    )
    context = RuntimeContext.for_test(runtime, repo_root=project)
    captured: list[dict[str, object]] = []

    def fake_import(**kwargs):
        captured.append(kwargs)
        return {"status": "pass", "mode": "projected", "projection": projection}

    monkeypatch.setattr(
        "getinfo.pipeline.contract_runner.import_runtime_state_to_capsule",
        fake_import,
    )

    result = run_contract(
        contract_path,
        project_root=project,
        dry_run=False,
        run_id="projected_runtime_state_run",
        runtime_context=context,
    )

    assert result["status"] == "passed"
    assert len(captured) == 1
    assert captured[0]["projection"] == projection
    trace = read_jsonl(Path(result["artifact_dir"]) / "trace.jsonl")
    assert any(
        event.get("event") == "runtime_state.imported"
        and event.get("result", {}).get("mode") == "projected"
        for event in trace
    )


def test_contract_runner_reuses_existing_run_capsule_without_stale_runtime_import(
    tmp_path: Path,
) -> None:
    project = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    run_id = "resumed_runtime_state_run"
    contract_path = _write_minimal_contract_project(
        project,
        contract={
            "id": "resumed_runtime_state",
            "preflight": {
                "require_writable_artifacts": True,
                "forbid_enabled_providers": [],
                "require_codex_auth": False,
            },
            "steps": [],
        },
    )
    context = RuntimeContext.for_test(runtime, repo_root=project)
    runtime_state_db = context.runtime_state_db
    capsule_dir = context.artifact_root / "2026-07-17" / run_id
    capsule_db = capsule_dir / "run.sqlite"
    init_sqlite(runtime_state_db)
    init_sqlite(capsule_db)
    task_sql = """
        INSERT INTO exploration_tasks
          (id, topic_id, task_type, status, priority, privacy_scope, query,
           rationale, task_json, created_at, updated_at)
        VALUES
          ('task_resume_guard', 'topic_runtime', 'paper_lineage_search', ?, 'p0',
           'public', 'resume guard query', 'prevent stale state rollback', '{}',
           '2026-07-17T00:00:00Z', '2026-07-17T00:00:00Z')
    """
    with sqlite3.connect(runtime_state_db) as conn:
        conn.execute(task_sql, ("candidate",))
        conn.commit()
    with sqlite3.connect(capsule_db) as conn:
        conn.execute(task_sql, ("completed",))
        conn.execute(
            """
            INSERT INTO runs (id, contract_id, status, started_at, artifact_dir)
            VALUES (?, 'resumed_runtime_state', 'running',
                    '2026-07-17T00:00:00Z', ?)
            """,
            (run_id, str(capsule_dir)),
        )
        conn.commit()

    result = run_contract(
        contract_path,
        project_root=project,
        dry_run=False,
        run_id=run_id,
        runtime_context=context,
    )

    with sqlite3.connect(capsule_db) as conn:
        capsule_status = conn.execute(
            "SELECT status FROM exploration_tasks WHERE id='task_resume_guard'"
        ).fetchone()[0]
    with sqlite3.connect(runtime_state_db) as conn:
        runtime_status = conn.execute(
            "SELECT status FROM exploration_tasks WHERE id='task_resume_guard'"
        ).fetchone()[0]
    trace = read_jsonl(capsule_dir / "trace.jsonl")

    assert result["status"] == "passed"
    assert capsule_status == "completed"
    assert runtime_status == "completed"
    assert any(
        event.get("event") == "runtime_state.import_skipped"
        and event.get("reason") == "existing_run_capsule"
        for event in trace
    )


def test_contract_runner_schedule_can_target_source_universe_backlog(tmp_path: Path, monkeypatch) -> None:
    project = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    runtime_state_db = runtime / "data" / "runtime.sqlite"
    (project / "config").mkdir(parents=True)
    (project / "contracts").mkdir()
    (project / "config/models.yaml").write_text(json.dumps({"providers": {}}), encoding="utf-8")
    (project / "config/sources-registry.yaml").write_text(json.dumps({"sources": []}), encoding="utf-8")
    (project / "config/people-registry.yaml").write_text(json.dumps({"people": []}), encoding="utf-8")
    init_sqlite(runtime_state_db)
    now = "2026-06-17T00:00:00Z"
    with sqlite3.connect(runtime_state_db) as conn:
        conn.executemany(
            """
            INSERT INTO exploration_tasks
              (id, topic_id, task_type, status, priority, privacy_scope, query, rationale, task_json, created_at, updated_at)
            VALUES (?, 'topic_runtime', ?, 'candidate', 'p0', 'public', ?, 'targeted schedule test', ?, ?, ?)
            """,
            [
                (
                    "task_old_backlog",
                    "paper_lineage_search",
                    "old task should stay candidate",
                    json.dumps({"generated_by": "old_loop"}, ensure_ascii=False),
                    now,
                    now,
                ),
                (
                    "task_source_universe",
                    "opportunity_search",
                    "source universe task should queue",
                    json.dumps({"generated_by": "source_universe.plan"}, ensure_ascii=False),
                    now,
                    now,
                ),
            ],
        )
        conn.commit()
    contract = {
        "id": "runtime_state_targeted_backlog",
        "preflight": {
            "require_writable_artifacts": True,
            "forbid_enabled_providers": [],
            "require_codex_auth": False,
        },
        "steps": [
            {
                "id": "schedule_source_universe_backlog",
                "type": "exploration.schedule",
                "limit": 5,
                "budget_points": 5,
                "execute_private": False,
                "generated_by": "source_universe.plan",
            }
        ],
    }
    contract_path = project / "contracts/runtime-state-targeted-backlog.yaml"
    contract_path.write_text(json.dumps(contract), encoding="utf-8")
    monkeypatch.setenv("GETINFO_RUNTIME_PROFILE", "vps_public")
    monkeypatch.setenv("GETINFO_HOME", str(runtime))
    monkeypatch.setenv("GETINFO_RUNTIME_STATE_DB", str(runtime_state_db))

    result = run_contract(contract_path, project_root=project, dry_run=False, run_id="runtime_state_targeted_run")

    assert result["status"] == "passed"
    with sqlite3.connect(runtime_state_db) as conn:
        statuses = {
            row[0]: row[1]
            for row in conn.execute("SELECT id, status FROM exploration_tasks ORDER BY id").fetchall()
        }
    assert statuses == {
        "task_old_backlog": "candidate",
        "task_source_universe": "queued",
    }


def test_contract_runner_initializes_and_mirrors_postgres_when_database_url_is_set(
    tmp_path: Path,
    monkeypatch,
) -> None:
    project = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    (project / "config").mkdir(parents=True)
    (project / "contracts").mkdir()
    (project / "config/models.yaml").write_text(json.dumps({"providers": {}}), encoding="utf-8")
    (project / "config/sources-registry.yaml").write_text(json.dumps({"sources": []}), encoding="utf-8")
    (project / "config/people-registry.yaml").write_text(json.dumps({"people": []}), encoding="utf-8")
    contract = {
        "id": "postgres_mirror",
        "preflight": {"require_writable_artifacts": True, "forbid_enabled_providers": []},
        "steps": [{"id": "noop", "type": "collector.noop", "source_id": "src_pg"}],
    }
    contract_path = project / "contracts/postgres-mirror.yaml"
    contract_path.write_text(json.dumps(contract), encoding="utf-8")
    monkeypatch.setenv("GETINFO_RUNTIME_PROFILE", "vps_public")
    monkeypatch.setenv("GETINFO_HOME", str(runtime))
    monkeypatch.setenv("GETINFO_DATABASE_URL", "postgresql://user:secret@example.test/getinformation")
    calls: dict[str, str] = {}

    def fake_init_runtime_database(*args, **kwargs):
        calls["init"] = "called"
        return {"status": "passed", "command_preview": ["psql", "<GETINFO_DATABASE_URL>", "-f", "schema.sql"]}

    def fake_mirror_sqlite_to_postgres(*, sqlite_path, database_url):
        calls["mirror"] = str(sqlite_path)
        assert database_url == "postgresql://user:secret@example.test/getinformation"
        return {"status": "pass", "table_count": 1, "row_count": 1, "tables": {"runs": 1}}

    def fake_ensure_sqlite_cache_from_postgres(*, sqlite_path, database_url, force):
        calls["hydrate"] = str(sqlite_path)
        assert database_url == "postgresql://user:secret@example.test/getinformation"
        assert force is False
        init_sqlite(sqlite_path)
        return {
            "status": "pass",
            "mode": "cache_rehydrated",
            "table_count": 1,
            "row_count": 1,
            "tables": {"runs": 1},
        }

    monkeypatch.setattr("getinfo.pipeline.contract_runner.init_runtime_database", fake_init_runtime_database)
    monkeypatch.setattr(
        "getinfo.pipeline.contract_runner.ensure_sqlite_cache_from_postgres",
        fake_ensure_sqlite_cache_from_postgres,
    )
    monkeypatch.setattr("getinfo.pipeline.contract_runner.mirror_sqlite_to_postgres", fake_mirror_sqlite_to_postgres)

    result = run_contract(contract_path, project_root=project, dry_run=False, run_id="postgres_mirror_run")
    trace = read_jsonl(Path(result["artifact_dir"]) / "trace.jsonl")

    assert result["status"] == "passed"
    assert calls["init"] == "called"
    assert calls["hydrate"].endswith("runtime.sqlite")
    assert calls["mirror"].endswith("run.sqlite")
    assert any(event["event"] == "postgres.schema_initialized" for event in trace)
    assert any(event["event"] == "postgres.state_cache_ensured" for event in trace)
    assert any(event["event"] == "postgres.mirrored" for event in trace)
    assert "secret" not in str(trace)


def test_contract_runner_fails_when_postgres_primary_mirror_fails(
    tmp_path: Path,
    monkeypatch,
) -> None:
    project = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    (project / "config").mkdir(parents=True)
    (project / "contracts").mkdir()
    (project / "config/models.yaml").write_text(json.dumps({"providers": {}}), encoding="utf-8")
    (project / "config/sources-registry.yaml").write_text(json.dumps({"sources": []}), encoding="utf-8")
    (project / "config/people-registry.yaml").write_text(json.dumps({"people": []}), encoding="utf-8")
    contract = {
        "id": "postgres_mirror_failure",
        "preflight": {"require_writable_artifacts": True, "forbid_enabled_providers": []},
        "steps": [{"id": "noop", "type": "collector.noop", "source_id": "src_pg"}],
    }
    contract_path = project / "contracts/postgres-mirror-failure.yaml"
    contract_path.write_text(json.dumps(contract), encoding="utf-8")
    monkeypatch.setenv("GETINFO_RUNTIME_PROFILE", "vps_public")
    monkeypatch.setenv("GETINFO_HOME", str(runtime))
    monkeypatch.setenv("GETINFO_DATABASE_URL", "postgresql://user:secret@example.test/getinformation")

    monkeypatch.setattr(
        "getinfo.pipeline.contract_runner.init_runtime_database",
        lambda *args, **kwargs: {"status": "passed"},
    )
    monkeypatch.setattr(
        "getinfo.pipeline.contract_runner.ensure_sqlite_cache_from_postgres",
        lambda **kwargs: {"status": "pass", "table_count": 0, "row_count": 0},
    )
    monkeypatch.setattr(
        "getinfo.pipeline.contract_runner.mirror_sqlite_to_postgres",
        lambda **kwargs: {
            "status": "failed_mirror",
            "error_type": "UniqueViolation",
            "error": "Postgres mirror failed after connection.",
        },
    )

    result = run_contract(
        contract_path,
        project_root=project,
        dry_run=False,
        run_id="postgres_mirror_failure_run",
    )
    trace = read_jsonl(Path(result["artifact_dir"]) / "trace.jsonl")
    summary = json.loads((Path(result["artifact_dir"]) / "summary.json").read_text(encoding="utf-8"))

    assert result["status"] == "failed"
    assert summary["status"] == "failed"
    assert any(
        event["event"] == "postgres.mirror_failed"
        and event["result"]["error_type"] == "UniqueViolation"
        for event in trace
    )
    assert "secret" not in str(trace)


def test_contract_runner_stops_before_steps_when_postgres_primary_hydration_fails(
    tmp_path: Path,
    monkeypatch,
) -> None:
    project = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    (project / "config").mkdir(parents=True)
    (project / "contracts").mkdir()
    (project / "config/models.yaml").write_text(
        json.dumps({"providers": {}}), encoding="utf-8"
    )
    (project / "config/sources-registry.yaml").write_text(
        json.dumps({"sources": []}), encoding="utf-8"
    )
    (project / "config/people-registry.yaml").write_text(
        json.dumps({"people": []}), encoding="utf-8"
    )
    contract = {
        "id": "postgres_hydration_failure",
        "preflight": {
            "require_writable_artifacts": True,
            "forbid_enabled_providers": [],
        },
        "steps": [
            {"id": "must_not_run", "type": "collector.noop", "source_id": "src_pg"}
        ],
    }
    contract_path = project / "contracts/postgres-hydration-failure.yaml"
    contract_path.write_text(json.dumps(contract), encoding="utf-8")
    monkeypatch.setenv("GETINFO_RUNTIME_PROFILE", "vps_public")
    monkeypatch.setenv("GETINFO_HOME", str(runtime))
    monkeypatch.setenv(
        "GETINFO_DATABASE_URL",
        "postgresql://user:secret@example.test/getinformation",
    )
    monkeypatch.setattr(
        "getinfo.pipeline.contract_runner.init_runtime_database",
        lambda *args, **kwargs: {"status": "passed"},
    )
    monkeypatch.setattr(
        "getinfo.pipeline.contract_runner.ensure_sqlite_cache_from_postgres",
        lambda **kwargs: {
            "status": "failed_hydration",
            "error_type": "OperationalError",
            "error": "Postgres state hydration failed before atomic replacement.",
        },
    )

    result = run_contract(
        contract_path,
        project_root=project,
        dry_run=False,
        run_id="postgres_hydration_failure_run",
    )
    trace = read_jsonl(Path(result["artifact_dir"]) / "trace.jsonl")

    assert result["status"] == "failed_postgres_hydration"
    assert any(event["event"] == "postgres.state_hydration_failed" for event in trace)
    assert not any(event.get("step_id") == "must_not_run" for event in trace)
    assert "secret" not in str(trace)


def test_failed_preflight_blocks_enabled_disabled_provider(tmp_path: Path) -> None:
    project = tmp_path
    (project / "config").mkdir()
    (project / "contracts").mkdir()
    (project / "config/models.yaml").write_text(
        json.dumps({"providers": {"grok_xai": {"status": "active"}}}),
        encoding="utf-8",
    )
    (project / "config/sources-registry.yaml").write_text(json.dumps({"sources": []}), encoding="utf-8")
    (project / "config/people-registry.yaml").write_text(json.dumps({"people": []}), encoding="utf-8")
    contract = {
        "id": "blocked",
        "preflight": {
            "require_writable_artifacts": True,
            "forbid_enabled_providers": ["grok_xai"],
            "require_codex_auth": False
        },
        "steps": [{"id": "should_not_run", "type": "collector.noop", "source_id": "src"}]
    }
    contract_path = project / "contracts/blocked.yaml"
    contract_path.write_text(json.dumps(contract), encoding="utf-8")

    result = run_contract(contract_path, project_root=project, dry_run=True, run_id="blocked_run")

    assert result["status"] == "failed_preflight"
    trace = read_jsonl(Path(result["artifact_dir"]) / "trace.jsonl")
    assert any(event["event"] == "preflight.failed" for event in trace)
    assert not any(event.get("step", {}).get("id") == "should_not_run" for event in trace)


def test_failed_preflight_does_not_import_or_export_runtime_state(
    tmp_path: Path,
    monkeypatch,
) -> None:
    project = tmp_path / "repo"
    (project / "config").mkdir(parents=True)
    (project / "contracts").mkdir()
    (project / "config/models.yaml").write_text(
        json.dumps({"providers": {}}), encoding="utf-8"
    )
    (project / "config/sources-registry.yaml").write_text(
        json.dumps({"sources": []}), encoding="utf-8"
    )
    (project / "config/people-registry.yaml").write_text(
        json.dumps({"people": []}), encoding="utf-8"
    )
    contract_path = project / "contracts/blocked.yaml"
    contract_path.write_text(
        json.dumps(
            {
                "id": "blocked_before_state_copy",
                "preflight": {"require_writable_artifacts": True},
                "steps": [],
            }
        ),
        encoding="utf-8",
    )
    state_calls: list[str] = []

    def fail_preflight(*args, **kwargs):
        raise PreflightError("model route unavailable")

    monkeypatch.setattr("getinfo.pipeline.contract_runner.run_preflight", fail_preflight)
    monkeypatch.setattr(
        "getinfo.pipeline.contract_runner.import_runtime_state_to_capsule",
        lambda **kwargs: state_calls.append("import"),
    )
    monkeypatch.setattr(
        "getinfo.pipeline.contract_runner.export_capsule_to_runtime_state",
        lambda **kwargs: state_calls.append("export"),
    )
    context = RuntimeContext.for_test(
        tmp_path / "runtime",
        repo_root=project,
    )

    result = run_contract(
        contract_path,
        project_root=project,
        run_id="blocked_before_state_copy",
        runtime_context=context,
    )

    assert result["status"] == "failed_preflight"
    assert state_calls == []
    assert (Path(result["artifact_dir"]) / "run.sqlite").exists()


def _seed_external_personal_feed_db(db_path: Path) -> None:
    init_sqlite(db_path)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO personal_feed_items
              (id, snapshot_id, source_id, item_url, title, author_name, excerpt, collected_at,
               item_status, judgment, privacy_level, publishable, raw_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
            """,
            (
                "pfi_test_private",
                "snap_private",
                "src_zhihu_collection_747285069",
                "https://www.zhihu.com/question/1/answer/2",
                "Private feed item",
                "陈天奇",
                "Interesting MLSys answer",
                "2026-06-04T00:00:00Z",
                "valuable",
                '{"value_score": 44, "tags": ["mlsys"]}',
                "private_personalized",
                '{"author_url":"https://www.zhihu.com/people/chen-tianqi"}',
            ),
        )
        conn.execute(
            """
            INSERT INTO raw_events (id, source_id, url, title, fetched_at, provenance_json, raw_json)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "raw_private_1",
                "src_zhihu_collection_747285069",
                "https://www.zhihu.com/question/1/answer/2",
                "Private feed item",
                "2026-06-04T00:00:00Z",
                '{"collector":"zhihu_detail_collect"}',
                '{"platform":"zhihu","text_length":1600}',
            ),
        )
        conn.execute(
            """
            INSERT INTO normalized_events (id, raw_event_id, canonical_url, fingerprint, normalized_json)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                "norm_private_1",
                "raw_private_1",
                "https://www.zhihu.com/question/1/answer/2",
                "zhihu-private-1",
                '{"title":"Private feed item","summary":"Long MLSys answer","content_excerpt":"Long enough private text","text_length":1600,"privacy_level":"private_personalized","commentary_source":false,"topic_ids":["topic_research_workflow"]}',
            ),
        )
        conn.execute(
            """
            INSERT INTO personal_feed_item_details
              (feed_item_id, detail_status, fetch_method, canonical_url, raw_event_id,
               normalized_event_id, content_artifact_id, raw_artifact_id, screenshot_artifact_id,
               text_length, image_count, outbound_link_count, last_fetched_at, error_message, raw_json)
            VALUES (?, 'fetched', 'safari_ax', ?, ?, ?, NULL, NULL, NULL, 1600, 0, 1, ?, NULL, ?)
            """,
            (
                "pfi_test_private",
                "https://www.zhihu.com/question/1/answer/2",
                "raw_private_1",
                "norm_private_1",
                "2026-06-04T00:00:00Z",
                '{"platform":"zhihu","text_length":1600}',
            ),
        )
        conn.commit()


def test_hybrid_local_contract_runs_private_papers_and_graph(tmp_path: Path, monkeypatch) -> None:
    project = tmp_path
    (project / "config").mkdir()
    (project / "contracts").mkdir()
    (project / "artifacts/personal-feeds").mkdir(parents=True)
    (project / "config/models.yaml").write_text(json.dumps({"providers": {}}), encoding="utf-8")
    (project / "config/output-products.yaml").write_text(
        (Path.cwd() / "config/output-products.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    (project / "config/sources-registry.yaml").write_text(
        json.dumps(
            {
                "sources": [
                    {
                        "id": "src_zhihu_collection_747285069",
                        "name": "Zhihu Collection",
                        "type": "personal_collection",
                        "platform": "zhihu",
                        "status": "probation",
                        "tier": 2,
                        "collector": "logged_in_browser_snapshot",
                    },
                    {
                        "id": "src_arxiv_cs_ai",
                        "name": "arXiv cs.AI",
                        "type": "paper_index",
                        "platform": "arxiv",
                        "status": "probation",
                        "tier": 1,
                        "collector": "paper_sources",
                        "query": "cat:cs.AI",
                        "max_results": 3,
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    (project / "config/people-registry.yaml").write_text(
        json.dumps(
            {
                "people": [
                    {
                        "id": "person_simon_willison",
                        "display_name": "Simon Willison",
                        "handles": {"x": "simonw"},
                        "priority": "p0",
                        "status": "probation",
                        "trust_score": 9,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    contract = {
        "id": "hybrid_test",
        "preflight": {
            "require_writable_artifacts": True,
            "forbid_enabled_providers": [],
            "require_codex_auth": False,
            "require_rclone": False,
        },
        "steps": [
            {
                "id": "private",
                "type": "collector.personal_feeds",
                "db_path": "artifacts/personal-feeds/personal-feeds.sqlite",
                "source_ids": ["src_zhihu_collection_747285069"],
                "min_value_score": 25,
                "min_text_length": 800,
                "limit": 10,
            },
            {
                "id": "papers",
                "type": "collector.papers",
                "source_types": ["paper_index"],
                "max_results": 3,
            },
            {"id": "graph", "type": "collector.people_graph"},
            {"id": "queue", "type": "candidate_queue.build"},
            {"id": "score", "type": "ranker.score", "limit": 200},
            {
                "id": "report_family",
                "type": "report.generate",
                "products_path": "config/output-products.yaml",
                "product_ids": ["ai_daily_brief_obsidian_private", "research_brief", "ai_daily_brief_en"],
            },
        ],
    }
    contract_path = project / "contracts/hybrid-test.yaml"
    contract_path.write_text(json.dumps(contract), encoding="utf-8")
    _seed_external_personal_feed_db(project / "artifacts/personal-feeds/personal-feeds.sqlite")

    atom = """
    <feed xmlns="http://www.w3.org/2005/Atom">
      <entry>
        <id>http://arxiv.org/abs/2606.00001v1</id>
        <updated>2026-06-03T10:00:00Z</updated>
        <published>2026-06-03T10:00:00Z</published>
        <title>Agent workflow benchmark with code and dataset</title>
        <summary>Research benchmark for agent workflow evaluation with dataset and code release.</summary>
        <author><name>Simon Willison</name></author>
        <author><name>New Researcher</name></author>
        <link href="http://arxiv.org/abs/2606.00001v1" rel="alternate" type="text/html"/>
        <link title="pdf" href="http://arxiv.org/pdf/2606.00001v1" rel="related" type="application/pdf"/>
      </entry>
    </feed>
    """
    monkeypatch.setattr("getinfo.collectors.papers.fetch_xml", lambda url: ET.fromstring(atom))
    monkeypatch.setenv("GETINFO_RUNTIME_PROFILE", "local_dev")

    result = run_contract(contract_path, project_root=project, dry_run=False, run_id="hybrid_test_run")
    artifact_dir = Path(result["artifact_dir"])

    assert result["status"] == "passed"
    with sqlite3.connect(artifact_dir / "run.sqlite") as conn:
        raw_count = conn.execute("SELECT COUNT(*) FROM raw_events").fetchone()[0]
        entity_edge_count = conn.execute("SELECT COUNT(*) FROM entity_edges").fetchone()[0]
        score_count = conn.execute("SELECT COUNT(*) FROM signal_scores").fetchone()[0]
        report_count = conn.execute("SELECT COUNT(*) FROM report_outputs").fetchone()[0]
        imported_private = conn.execute(
            "SELECT COUNT(*) FROM normalized_events WHERE id = 'norm_private_1'"
        ).fetchone()[0]
    assert raw_count >= 2
    assert entity_edge_count >= 2
    assert score_count >= 1
    assert report_count == 3
    assert imported_private == 1
    report_dir = Path(os.environ["GETINFO_TEST_ROOT"]) / "artifacts" / "reports" / artifact_dir.parent.name
    assert (report_dir / "ai-daily-brief.obsidian-private.zh.md").exists()
    assert (report_dir / "research-brief.zh.md").exists()
    assert (report_dir / "ai-daily-brief.en.md").exists()
