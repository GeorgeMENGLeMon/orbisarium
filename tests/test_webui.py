from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from getinfo.storage.sqlite_capsule import init_sqlite
from getinfo.webui.server import (
    GetInfoWebServer,
    _preferred_capsule,
    _summarize_goal_autopilot,
    candidate_card_rows,
    dossier_monitor_summary,
    discover_reports,
    discover_runs,
    latest_capsule,
    opportunity_watch_summary,
    sqlite_overview,
    trace_tail,
)


@pytest.fixture(autouse=True)
def _use_explicit_temporary_webui_runtime(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """WebUI fixtures are runtime data, so keep them inside the test root."""

    monkeypatch.setenv("GETINFO_HOME", str(tmp_path))


def _read_json_url(url: str) -> tuple[int, dict]:
    with urllib.request.urlopen(url, timeout=5) as response:
        body = response.read().decode("utf-8")
        return response.status, json.loads(body)


def _start_server(server: GetInfoWebServer) -> threading.Thread:
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return thread


def _write_healthy_runtime(runtime: Path) -> None:
    run_dir = runtime / "artifacts" / "runs" / "2026-06-11" / "run_webui_health"
    report_dir = runtime / "artifacts" / "reports" / "2026-06-11"
    deployment_dir = runtime / "artifacts" / "deployment"
    backup_dir = runtime / "backups" / "runtime-bundles"
    (runtime / "data").mkdir(parents=True)
    (runtime / "data" / "runtime.sqlite").write_bytes(b"sqlite-placeholder")
    run_dir.mkdir(parents=True)
    (run_dir / "trace.jsonl").write_text('{"event":"run.finished"}\n', encoding="utf-8")
    (run_dir / "run.sqlite").write_bytes(b"sqlite-placeholder")
    report_dir.mkdir(parents=True)
    (report_dir / "daily.md").write_text("# Daily\n", encoding="utf-8")
    deployment_dir.mkdir(parents=True)
    (deployment_dir / "remote-vps-probe-20260611T010203Z.json").write_text(
        json.dumps({"status": "pass", "host": "info", "returncode": 0}, ensure_ascii=False),
        encoding="utf-8",
    )
    backup_dir.mkdir(parents=True)
    (backup_dir / "getinformation-runtime-20260611T010203Z.tar.gz").write_bytes(b"bundle")


def test_capsule_discovery_includes_nested_production_run_layout(
    tmp_path: Path,
) -> None:
    artifacts = tmp_path / "artifacts"
    stale = artifacts / "2026-07-20" / "stale_run" / "run.sqlite"
    current = (
        artifacts
        / "runs"
        / "2026-07-29"
        / "daily_heavy_current"
        / "run.sqlite"
    )
    stale.parent.mkdir(parents=True)
    current.parent.mkdir(parents=True)
    stale.write_bytes(b"stale")
    current.write_bytes(b"current")
    stale.touch()
    current.touch()
    stale_time = 1_700_000_000
    current_time = stale_time + 60
    os.utime(stale, (stale_time, stale_time))
    os.utime(current, (current_time, current_time))

    assert latest_capsule(artifacts) == current
    assert _preferred_capsule(artifacts) == current


def test_run_webui_script_help_bootstraps_repo_src_without_pythonpath() -> None:
    repo = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, "scripts/run_webui.py", "--help"],
        cwd=repo,
        env={"PATH": "/usr/bin:/bin"},
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0
    assert "--host" in result.stdout


def test_discover_runs_and_reports(tmp_path: Path) -> None:
    run_dir = tmp_path / "artifacts" / "runs" / "2026-05-27" / "daily_test"
    run_dir.mkdir(parents=True)
    (run_dir / "summary.json").write_text(
        json.dumps({"run_id": "daily_test", "status": "passed"}, ensure_ascii=False),
        encoding="utf-8",
    )
    (run_dir / "trace.jsonl").write_text('{"event":"run.finished"}\n', encoding="utf-8")

    report_dir = tmp_path / "artifacts" / "reports" / "2026-05-27"
    report_dir.mkdir(parents=True)
    (report_dir / "ai-daily-brief.md").write_text("# report\n", encoding="utf-8")

    runs = discover_runs(tmp_path / "artifacts" / "runs")
    reports = discover_reports(tmp_path / "artifacts" / "reports")

    assert runs
    assert runs[0].run_id == "daily_test"
    assert reports
    assert reports[0].name == "ai-daily-brief.md"


def test_trace_tail_bounds_large_jsonl_lines_without_losing_latest_events(
    tmp_path: Path,
) -> None:
    trace_path = tmp_path / "trace.jsonl"
    trace_path.write_text(
        "\n".join(
            [
                json.dumps({"event": "old", "payload": "x" * 300_000}),
                json.dumps({"event": "recent", "payload": "y" * 10_000}),
                json.dumps({"event": "finished", "status": "pass"}),
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    lines = trace_tail(
        trace_path,
        limit=2,
        max_bytes=32_000,
        max_line_chars=1_000,
    )

    assert len(lines) == 2
    assert '"event": "recent"' in lines[0]
    assert lines[0].endswith("... [truncated]")
    assert '"event": "finished"' in lines[1]
    assert sum(len(line) for line in lines) < 2_000


def test_candidate_card_rows_returns_unique_candidates_at_their_best_score(
    tmp_path: Path,
) -> None:
    db = tmp_path / "run.sqlite"
    init_sqlite(db)
    with sqlite3.connect(db) as conn:
        for candidate_id, seen_at in [
            ("candidate_a", "2026-07-29T01:00:00Z"),
            ("candidate_b", "2026-07-29T02:00:00Z"),
            ("candidate_c", "2026-07-29T03:00:00Z"),
        ]:
            conn.execute(
                """
                INSERT INTO candidate_items
                  (id, candidate_type, ref_type, ref_id, fingerprint, status, priority,
                   evidence_json, evidence_count, first_seen_at, last_seen_at)
                VALUES (?, 'event', 'normalized_event', ?, ?, 'candidate', 'p1',
                        '{}', 1, ?, ?)
                """,
                (
                    candidate_id,
                    f"event_{candidate_id}",
                    f"fingerprint_{candidate_id}",
                    seen_at,
                    seen_at,
                ),
            )
        for score_id, candidate_id, score in [
            ("score_a_old", "candidate_a", 10.0),
            ("score_a_best", "candidate_a", 90.0),
            ("score_b", "candidate_b", 80.0),
        ]:
            conn.execute(
                """
                INSERT INTO signal_scores
                  (id, candidate_id, run_id, algorithm_version, features_json,
                   final_score, noise_penalty, llm_adjustment, llm_review_json,
                   explanation, status, created_at)
                VALUES (?, ?, 'run_webui', 'test', '{}', ?, 0, 0, '{}',
                        'webui candidate ordering fixture', 'scored', 'now')
                """,
                (score_id, candidate_id, score),
            )

    rows = candidate_card_rows(db, limit=3)

    assert [row["id"] for row in rows] == [
        "candidate_a",
        "candidate_b",
        "candidate_c",
    ]
    assert [row["final_score"] for row in rows] == [90.0, 80.0, None]


def test_sqlite_overview_counts_known_tables(tmp_path: Path) -> None:
    db = tmp_path / "run.sqlite"
    init_sqlite(db)
    with sqlite3.connect(db) as conn:
        conn.execute(
            """
            INSERT INTO sources (id, name, type, platform, status, tier, parent_person_id, collector, raw_json)
            VALUES ('src_1', 'Source 1', 'official_blog', 'web', 'probation', 1, NULL, 'collector', '{}')
            """
        )
        conn.execute(
            """
            INSERT INTO candidate_items
              (id, candidate_type, ref_type, ref_id, fingerprint, status, priority, evidence_json,
               evidence_count, first_seen_at, last_seen_at)
            VALUES ('cand_1', 'event', 'normalized_event', 'norm_1', 'fp_1', 'candidate', 'p1', '{}', 1, 'now', 'now')
            """
        )
        conn.execute(
            """
            INSERT INTO source_documents
              (id, normalized_event_id, raw_event_id, source_url, title, source_type,
               privacy_scope, license_status, extraction_method, original_artifact_id,
               original_path, raw_json, created_at, updated_at)
            VALUES ('doc_1', 'norm_1', 'raw_1', 'https://example.com/doc', 'Doc',
                    'source_document', 'public', 'private_review_required',
                    'markdown_artifact', NULL, '/tmp/doc.md', '{}', 'now', 'now')
            """
        )
        conn.execute(
            """
            INSERT INTO document_chunks
              (id, document_id, chunk_index, block_ids_json, text, char_count,
               content_hash, raw_json, created_at)
            VALUES ('chunk_1', 'doc_1', 0, '[]', 'Grounding text', 14, 'hash', '{}', 'now')
            """
        )
        conn.execute(
            """
            INSERT INTO exploration_tasks
              (id, topic_id, parent_hypothesis_id, task_type, status, priority,
               privacy_scope, query, rationale, task_json, created_at, updated_at)
            VALUES ('task_1', 'topic_1', NULL, 'paper_lineage_search', 'queued',
                    'p0', 'public', 'query', 'rationale', '{}', 'now', 'now')
            """
        )
        conn.execute(
            """
            INSERT INTO research_ideas
              (id, topic_id, run_id, title, status, innovation_score, evidence_ids_json,
               idea_json, created_at, updated_at)
            VALUES ('idea_1', 'topic_1', 'run_1', 'Idea', 'candidate', 0.8,
                    '[]', '{}', 'now', 'now')
            """
        )
        conn.commit()

    overview = sqlite_overview(db)
    assert overview["available"] is True
    assert overview["counts"]["sources"] == 1
    assert overview["counts"]["candidate_items"] == 1
    assert overview["counts"]["source_documents"] == 1
    assert overview["counts"]["document_chunks"] == 1
    assert overview["counts"]["exploration_tasks"] == 1
    assert overview["counts"]["research_ideas"] == 1
    assert overview["candidate_status"]["candidate"] == 1


def test_dossier_monitor_exposes_research_state_and_open_work(tmp_path: Path) -> None:
    db = tmp_path / "run.sqlite"
    init_sqlite(db)
    with sqlite3.connect(db) as conn:
        conn.execute(
            """
            INSERT INTO research_dossiers
              (id, slug, title, thesis, status, maturity, priority, privacy_scope,
               primary_topic_id, version, created_at, updated_at, raw_json)
            VALUES
              ('dossier_test', 'test-dossier', 'Test Dossier', 'A falsifiable thesis.',
               'experimenting', 'program', 'p0', 'private', 'topic_test', 4,
               '2026-07-26T00:00:00Z', '2026-07-26T01:00:00Z', '{}')
            """
        )
        conn.execute(
            """
            INSERT INTO dossier_evidence
              (id, dossier_id, evidence_id, evidence_type, ref_type, ref_id,
               source_document_id, document_chunk_id, relation_type, claim_type,
               confidence, privacy_scope, position, added_at, raw_json)
            VALUES
              ('de_test', 'dossier_test', 'doc_test', 'document', 'source_document',
               'doc_test', 'doc_test', 'chunk_test', 'supports', 'fact', 0.91,
               'private', 0, '2026-07-26T00:10:00Z', '{}')
            """
        )
        conn.execute(
            """
            INSERT INTO dossier_questions
              (id, dossier_id, parent_question_id, question_text, status, priority,
               depth, answer_summary, evidence_ids_json, version, created_at, updated_at, raw_json)
            VALUES
              ('dq_open', 'dossier_test', NULL, 'What remains unknown?', 'open', 'p0',
               0, NULL, '["doc_test"]', 1, '2026-07-26T00:20:00Z',
               '2026-07-26T00:20:00Z', '{}')
            """
        )
        conn.execute(
            """
            INSERT INTO dossier_hypotheses
              (id, dossier_id, question_id, title, statement, status, confidence,
               falsification_criteria, evidence_ids_json, version, created_at, updated_at, raw_json)
            VALUES
              ('dh_test', 'dossier_test', 'dq_open', 'Measured improvement',
               'The candidate improves the frozen metric.', 'testing', 0.62,
               'No gain over the frozen baseline.', '["doc_test"]', 1,
               '2026-07-26T00:30:00Z', '2026-07-26T00:30:00Z', '{}')
            """
        )
        conn.execute(
            """
            INSERT INTO dossier_forecasts
              (id, dossier_id, hypothesis_id, title, forecast_text, horizon, status,
               confidence, trigger_conditions_json, disconfirming_conditions_json,
               evidence_ids_json, version, created_at, updated_at, raw_json)
            VALUES
              ('df_test', 'dossier_test', 'dh_test', 'Near-term adoption',
               'A second implementation will reproduce the gain.', '30-90d', 'watching',
               0.58, '["second implementation"]', '["no independent reproduction"]',
               '["doc_test"]', 1, '2026-07-26T00:40:00Z',
               '2026-07-26T00:40:00Z', '{}')
            """
        )
        conn.execute(
            """
            INSERT INTO dossier_actions
              (id, dossier_id, action_type, status, priority, objective, target_ref_type,
               target_ref_id, assigned_agent_id, privacy_scope, success_criteria_json,
               due_at, version, created_at, updated_at, raw_json)
            VALUES
              ('da_test', 'dossier_test', 'experiment', 'running', 'p0',
               'Run the frozen comparison.', 'hypothesis', 'dh_test', 'experiment_agent',
               'private', '["metric receipt exists"]', NULL, 1,
               '2026-07-26T00:50:00Z', '2026-07-26T00:50:00Z', '{}')
            """
        )
        conn.execute(
            """
            INSERT INTO dossier_snapshots
              (id, dossier_id, dossier_version, event_sequence_no, snapshot_json,
               content_sha256, created_at)
            VALUES
              ('ds_test', 'dossier_test', 4, 7, '{}',
               'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',
               '2026-07-26T01:00:00Z')
            """
        )
        conn.commit()

    payload = dossier_monitor_summary(db)

    assert payload["available"] is True
    assert payload["counts"]["experimenting"] == 1
    assert payload["summary"] == {
        "dossierCount": 1,
        "evidenceCount": 1,
        "openQuestionCount": 1,
        "activeHypothesisCount": 1,
        "activeForecastCount": 1,
        "openActionCount": 1,
    }
    item = payload["items"][0]
    assert item["id"] == "dossier_test"
    assert item["snapshotVersion"] == 4
    assert item["snapshotHash"].startswith("aaaaaaaaaaaa")
    assert item["openQuestionCount"] == 1
    assert item["openActionCount"] == 1
    assert payload["latestDetail"]["questions"][0]["text"] == "What remains unknown?"
    assert payload["latestDetail"]["hypotheses"][0]["title"] == "Measured improvement"
    assert payload["latestDetail"]["forecasts"][0]["horizon"] == "30-90d"
    assert payload["latestDetail"]["actions"][0]["objective"] == "Run the frozen comparison."

    server = GetInfoWebServer(("127.0.0.1", 0), tmp_path)
    server.runtime_state_db = db
    thread = _start_server(server)
    try:
        ui_payload = server._build_ui_payload({})
        monitor_payload = server.intelligence_monitor_payload()
        port = server.server_address[1]
        status, api_payload = _read_json_url(f"http://127.0.0.1:{port}/api/dossiers")
        detail_status, detail_payload = _read_json_url(
            f"http://127.0.0.1:{port}/api/dossiers/dossier_test"
        )
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()

    assert status == 200
    assert detail_status == 200
    assert api_payload["latestDossier"]["id"] == "dossier_test"
    assert detail_payload["summary"]["id"] == "dossier_test"
    assert detail_payload["paper_atlas"]["status"] == "empty"
    assert detail_payload["experiments"]["status"] == "empty"
    assert detail_payload["_meta"]["status"] == "ok"
    assert monitor_payload["dossiers"]["summary"]["openActionCount"] == 1
    assert ui_payload["dossiers"]["summary"]["activeHypothesisCount"] == 1
    assert ui_payload["counts"]["dossiers"] == "1"
    assert ui_payload["counts"]["dossier_open_actions"] == "1"


def test_dossier_workspace_degrades_optional_schema_without_hiding_core_state(
    tmp_path: Path,
) -> None:
    db = tmp_path / "legacy-run.sqlite"
    init_sqlite(db)
    with sqlite3.connect(db) as conn:
        conn.execute(
            """
            INSERT INTO research_dossiers
              (id, slug, title, thesis, status, maturity, priority, privacy_scope,
               primary_topic_id, version, created_at, updated_at, raw_json)
            VALUES
              ('dossier_legacy', 'legacy-dossier', 'Legacy Dossier',
               'Core research state must remain readable.', 'candidate', 'topic',
               'p0', 'private', NULL, 1, '2026-07-20T00:00:00Z',
               '2026-07-20T00:00:00Z', '{}')
            """
        )
        conn.execute(
            """
            INSERT INTO dossier_evidence
              (id, dossier_id, evidence_id, evidence_type, ref_type, ref_id,
               source_document_id, document_chunk_id, relation_type, claim_type,
               confidence, privacy_scope, position, added_at, raw_json)
            VALUES
              ('de_legacy', 'dossier_legacy', 'source_legacy', 'source',
               'source', 'source_legacy', NULL, NULL, 'supports', 'fact', 0.87,
               'private', 0, '2026-07-20T00:10:00Z', '{}')
            """
        )
        conn.execute("DROP TABLE paper_atlas_versions")
        conn.execute("DROP TABLE paper_atlases")
        conn.execute("DROP TABLE foresight_operations")
        conn.commit()

    server = GetInfoWebServer(("127.0.0.1", 0), tmp_path)
    server.runtime_state_db = db
    thread = _start_server(server)
    try:
        port = server.server_address[1]
        status, payload = _read_json_url(
            f"http://127.0.0.1:{port}/api/dossiers/dossier_legacy"
        )
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()

    assert status == 200
    assert payload["summary"]["title"] == "Legacy Dossier"
    assert payload["evidence"]["items"][0]["evidence_id"] == "source_legacy"
    assert payload["paper_atlas"]["status"] == "degraded"
    assert payload["review_history"]["status"] == "degraded"
    assert payload["_meta"]["status"] == "degraded"
    assert "no such table" not in " ".join(payload["_meta"]["issues"]).casefold()


def test_unified_preview_has_dossier_workspace() -> None:
    repo = Path(__file__).resolve().parents[1]
    index = (repo / "docs/ui-previews-v2/index.html").read_text(encoding="utf-8")
    state = (repo / "docs/ui-previews-v2/preview-state.js").read_text(encoding="utf-8")
    live_data = (repo / "docs/ui-previews-v2/webui-live-data.js").read_text(encoding="utf-8")

    assert 'data-link="research"' in index
    assert 'data-page="research"' in index
    assert "data-dossier-list" in index
    assert "data-dossier-detail" in index
    assert '"research"' in state
    assert "applyDossiers(data.dossiers" in live_data
    assert "data-dossier-id" in live_data
    assert "loadDossierWorkspace" in live_data
    assert "/api/dossiers/" in live_data
    assert "WORKSPACE_SECTION_PAGE_SIZE" in live_data
    assert "data-workspace-expand" in live_data
    assert "bindWorkspaceExpanders" in live_data


def test_dossier_monitor_selects_most_recent_detail_independent_of_priority(tmp_path: Path) -> None:
    db = tmp_path / "run.sqlite"
    init_sqlite(db)
    with sqlite3.connect(db) as conn:
        conn.executemany(
            """
            INSERT INTO research_dossiers
              (id, slug, title, thesis, status, maturity, priority, privacy_scope,
               primary_topic_id, version, created_at, updated_at, raw_json)
            VALUES (?, ?, ?, ?, 'candidate', 'live_topic_sync', ?, 'private', ?, 1, ?, ?, '{}')
            """,
            [
                (
                    "dossier_old_p0",
                    "old-p0",
                    "Old P0",
                    "Older but higher-priority dossier.",
                    "p0",
                    "topic_old",
                    "2026-07-25T00:00:00Z",
                    "2026-07-25T01:00:00Z",
                ),
                (
                    "dossier_new_p1",
                    "new-p1",
                    "New P1",
                    "Most recently updated dossier.",
                    "p1",
                    "topic_new",
                    "2026-07-26T00:00:00Z",
                    "2026-07-26T01:00:00Z",
                ),
            ],
        )
        conn.commit()

    payload = dossier_monitor_summary(db)

    assert payload["items"][0]["id"] == "dossier_old_p0"
    assert payload["latestDossier"]["id"] == "dossier_new_p1"


def test_resolve_preview_file_stays_within_allowed_roots(tmp_path: Path) -> None:
    preview_dir = tmp_path / "docs" / "ui-previews"
    preview_dir.mkdir(parents=True)
    (preview_dir / "index.html").write_text("<html></html>", encoding="utf-8")

    artifact_dir = tmp_path / "artifacts" / "ui-previews"
    artifact_dir.mkdir(parents=True)
    (artifact_dir / "gallery.html").write_text("<html></html>", encoding="utf-8")

    preview_v2_dir = tmp_path / "docs" / "ui-previews-v2"
    preview_v2_dir.mkdir(parents=True)
    (preview_v2_dir / "index.html").write_text("<html></html>", encoding="utf-8")

    artifact_v2_dir = tmp_path / "artifacts" / "ui-previews-v2"
    artifact_v2_dir.mkdir(parents=True)
    (artifact_v2_dir / "gallery.html").write_text("<html></html>", encoding="utf-8")

    server = GetInfoWebServer(("127.0.0.1", 0), tmp_path)
    try:
        assert server.resolve_preview_file("index.html", generated=False) == (preview_dir / "index.html")
        assert server.resolve_preview_file("gallery.html", generated=True) == (artifact_dir / "gallery.html")
        assert server.resolve_preview_file("../secret.txt", generated=False) is None
        assert server.resolve_preview_v2_file("index.html", generated=False) == (preview_v2_dir / "index.html")
        assert server.resolve_preview_v2_file("gallery.html", generated=True) == (artifact_v2_dir / "gallery.html")
        assert server.resolve_preview_v2_file("../secret.txt", generated=False) is None
    finally:
        server.server_close()


def test_webui_uses_runtime_profile_roots(tmp_path: Path, monkeypatch) -> None:
    runtime = tmp_path / "runtime"
    project = tmp_path / "repo"
    (project / "docs" / "ui-previews").mkdir(parents=True)
    (project / "docs" / "ui-previews-v2").mkdir(parents=True)
    monkeypatch.setenv("GETINFO_RUNTIME_PROFILE", "portable_pc")
    monkeypatch.setenv("GETINFO_HOME", str(runtime))

    server = GetInfoWebServer(("127.0.0.1", 0), project)
    try:
        assert server.artifacts_root == runtime / "artifacts" / "runs"
        assert server.reports_root == runtime / "artifacts" / "reports"
        assert server.feedback_db == runtime / "artifacts" / "feedback.sqlite"
    finally:
        server.server_close()


def test_render_unified_app_injects_server_data(tmp_path: Path) -> None:
    preview_v2_dir = tmp_path / "docs" / "ui-previews-v2"
    preview_v2_dir.mkdir(parents=True)
    (preview_v2_dir / "index.html").write_text(
        """<!doctype html><html><head>
<link rel="stylesheet" href="obsidian-fonts.css">
<link rel="stylesheet" href="preview-shell.css">
</head><body><!--SERVER_DATA-->
<script src="preview-state.js"></script>
<script src="detail-data.js"></script>
<script src="webui-live-data.js"></script>
<script src="detail-view.js"></script>
</body></html>""",
        encoding="utf-8",
    )

    run_dir = tmp_path / "artifacts" / "runs" / "2026-05-27" / "daily_20260527T120000Z_demo"
    run_dir.mkdir(parents=True)
    (run_dir / "summary.json").write_text(
        json.dumps({"run_id": "daily_20260527T120000Z_demo", "status": "passed"}, ensure_ascii=False),
        encoding="utf-8",
    )
    (run_dir / "trace.jsonl").write_text('{"event":"run.finished"}\n', encoding="utf-8")
    init_sqlite(run_dir / "run.sqlite")

    report_dir = tmp_path / "artifacts" / "reports" / "2026-05-27"
    report_dir.mkdir(parents=True)
    (report_dir / "ai-daily-brief.zh.md").write_text(
        """# AI 日报 — 2026-05-27

## 今日最重要 3-5 条

### 1. Test Signal
类型：研究 / workflow
评分：88
置信度：高
状态：accepted

摘要：

这是一个测试信号，用来验证统一壳已经接到真实 Python WebUI。

为什么重要：

它说明服务端已经能把报告和运行数据拼进统一 UI。

来源：

- [Canonical source](https://example.com/test-signal)
""",
        encoding="utf-8",
    )
    (report_dir / "ai-daily-brief.obsidian-private.zh.md").write_text(
        """# AI Daily Brief — 2026-05-27

## Recent Signals

### 1. Preferred Private Daily

- 中文判断：这是新版 Obsidian 私人日报。

> [!info]- English snapshot
> **Original title:** Preferred Private Daily
""",
        encoding="utf-8",
    )

    server = GetInfoWebServer(("127.0.0.1", 0), tmp_path)
    try:
        html_bytes = server.render_unified_app({})
        html_text = html_bytes.decode("utf-8")
        assert "window.GETINFO_SERVER_DATA" in html_text
        assert "Preferred Private Daily" in html_text
        assert "ai-daily-brief.obsidian-private.zh" in html_text
    finally:
        server.server_close()


def test_render_unified_app_reuses_cached_default_payload(tmp_path: Path) -> None:
    preview_v2_dir = tmp_path / "docs" / "ui-previews-v2"
    preview_v2_dir.mkdir(parents=True)
    (preview_v2_dir / "index.html").write_text(
        "<!doctype html><html><body><!--SERVER_DATA--></body></html>",
        encoding="utf-8",
    )
    server = GetInfoWebServer(("127.0.0.1", 0), tmp_path)
    calls = 0

    def build_payload(_params: dict[str, list[str]]) -> dict:
        nonlocal calls
        calls += 1
        return {"meta": {"briefId": "cached-payload"}}

    server._build_ui_payload = build_payload  # type: ignore[method-assign]
    try:
        first = server.render_unified_app({}).decode("utf-8")
        second = server.render_unified_app({"page": ["sources"]}).decode("utf-8")
    finally:
        server.server_close()

    assert calls == 1
    assert "cached-payload" in first
    assert "cached-payload" in second


def test_render_unified_app_exposes_exploration_backlog(tmp_path: Path) -> None:
    preview_v2_dir = tmp_path / "docs" / "ui-previews-v2"
    preview_v2_dir.mkdir(parents=True)
    (preview_v2_dir / "index.html").write_text(
        "<!doctype html><html><body><!--SERVER_DATA--><div data-action-queue></div></body></html>",
        encoding="utf-8",
    )

    run_dir = tmp_path / "artifacts" / "runs" / "2026-06-09" / "daily_20260609T120000Z_demo"
    run_dir.mkdir(parents=True)
    (run_dir / "summary.json").write_text(
        json.dumps({"run_id": "daily_20260609T120000Z_demo", "status": "passed"}, ensure_ascii=False),
        encoding="utf-8",
    )
    (run_dir / "trace.jsonl").write_text('{"event":"run.finished"}\n', encoding="utf-8")
    init_sqlite(run_dir / "run.sqlite")
    with sqlite3.connect(run_dir / "run.sqlite") as conn:
        conn.execute(
            """
            INSERT INTO research_topics (id, title, status, priority, raw_json, created_at, updated_at)
            VALUES ('topic_webui_backlog', 'WebUI Backlog', 'active', 'p0', '{}', 'now', 'now')
            """
        )
        conn.execute(
            """
            INSERT INTO exploration_tasks
              (id, topic_id, parent_hypothesis_id, task_type, status, priority, privacy_scope,
               query, rationale, task_json, created_at, updated_at)
            VALUES ('task_webui_backlog', 'topic_webui_backlog', NULL, 'paper_lineage_search',
                    'queued', 'p0', 'public', 'world model paper lineage',
                    'Find paper lineage for dashboard visibility.', ?, 'now', 'now')
            """,
            (
                json.dumps(
                    {
                        "research_task_spec": {
                            "provider_hints": ["arxiv_api", "openalex", "github_repos"],
                            "evidence_expectations": ["paper_or_preprint", "code_or_dataset"],
                            "output_routes": ["topic_backfill", "research_invention"],
                        }
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        conn.execute(
            """
            INSERT INTO exploration_tasks
              (id, topic_id, parent_hypothesis_id, task_type, status, priority, privacy_scope,
               query, rationale, task_json, created_at, updated_at)
            VALUES ('task_private_backlog', 'topic_webui_backlog', NULL, 'private_browser_followup',
                    'candidate', 'p2', 'private_personalized', 'private notes follow-up',
                    'Requires local browser profile.', '{}', 'now', 'now')
            """
        )
        conn.execute(
            """
            INSERT INTO research_ideas
              (id, topic_id, run_id, title, status, innovation_score, evidence_ids_json, idea_json, created_at, updated_at)
            VALUES ('idea_webui_experiment', 'topic_webui_backlog', 'webui_test',
                    'World model evaluation workbench', 'candidate', 0.8,
                    '[]', '{}', 'now', 'now')
            """
        )
        conn.execute(
            """
            INSERT INTO experiment_blueprints
              (id, topic_id, research_idea_id, tier, experiment_type, title, status,
               dataset, code_plan, compute_estimate, evaluation_metric, falsification_criteria,
               blueprint_json, created_at, updated_at)
            VALUES ('blueprint_webui_smoke', 'topic_webui_backlog', 'idea_webui_experiment',
                    'smoke_test', 'world_model_eval', 'World model intervention smoke test',
                    'candidate', 'synthetic room transitions',
                    'Build a tiny intervention benchmark and compare rollout consistency.',
                    'local CPU/GPU', 'intervention consistency score',
                    'No difference from a video-only baseline.',
                    '{}', 'now', 'now')
            """
        )
        conn.execute(
            """
            INSERT INTO experiment_runs
              (id, run_id, analysis_artifact_id, topic_id, status, experiment_type,
               title, plan_json, started_at, finished_at, raw_json)
            VALUES ('experiment_webui_recent', 'webui_test', NULL, 'topic_webui_backlog',
                    'executed_passed', 'world_model_eval', 'Recent executed experiment',
                    '{}', 'now', 'now', '{}')
            """
        )
        conn.execute(
            """
            INSERT INTO result_evaluations
              (id, experiment_run_id, status, metric_json, finding, raw_json, created_at)
            VALUES ('eval_webui_recent', 'experiment_webui_recent', 'passed', '{}',
                    'Execution passed.', '{}', 'now')
            """
        )
        conn.execute(
            """
            INSERT INTO research_institute_cycles
              (id, run_id, cycle_type, status, selected_topics_json, portfolio_json,
               action_summary_json, artifact_path, created_at, updated_at)
            VALUES ('cycle_webui', 'webui_test', 'private_research_institute_loop',
                    'pass', '[]', '[]', '{"action_count": 1}',
                    '/tmp/research-institute-cycle.json', 'now', 'now')
            """
        )
        conn.execute(
            """
            INSERT INTO hypothesis_portfolio_items
              (id, cycle_id, topic_id, hypothesis_id, research_idea_id, status, score,
               thesis, evidence_ids_json, next_action_json, created_at, updated_at)
            VALUES ('portfolio_webui', 'cycle_webui', 'topic_webui_backlog',
                    'hyp_webui', 'idea_webui_experiment', 'ready_for_experiment',
                    88.5, 'Controllable world-model evaluation is the bottleneck',
                    '[]', '{"type": "run_or_review_experiment"}', 'now', 'now')
            """
        )
        conn.execute(
            """
            INSERT INTO research_action_items
              (id, cycle_id, topic_id, action_type, status, priority, target_ref_type,
               target_ref_id, action_json, created_at, updated_at)
            VALUES ('action_webui', 'cycle_webui', 'topic_webui_backlog',
                    'run_or_review_experiment', 'queued', 'p0',
                    'experiment_blueprint', 'blueprint_webui_smoke',
                    '{"title": "Run/review world-model intervention experiment"}',
                    'now', 'now')
            """
        )
        conn.commit()

    server = GetInfoWebServer(("127.0.0.1", 0), tmp_path)
    try:
        payload = server._build_ui_payload({})
        html_text = server.render_unified_app({}).decode("utf-8")
    finally:
        server.server_close()

    assert payload["explorationBacklog"]["counts"]["queued"] == 1
    assert payload["explorationBacklog"]["counts"]["candidate"] == 1
    assert payload["experimentBacklog"]["counts"]["candidate"] == 1
    assert payload["experimentBacklog"]["runCounts"]["executed_passed"] == 1
    assert payload["experimentBacklog"]["recentRuns"][0]["evaluationStatus"] == "passed"
    assert payload["researchInstitute"]["latestCycle"]["id"] == "cycle_webui"
    assert payload["researchInstitute"]["portfolio"][0]["thesis"] == "Controllable world-model evaluation is the bottleneck"
    assert payload["researchInstitute"]["actions"][0]["actionType"] == "run_or_review_experiment"
    assert payload["explorationBacklog"]["privacyCounts"]["private_personalized"] == 1
    assert payload["explorationBacklog"]["items"][0]["title"] == "world model paper lineage"
    assert payload["explorationBacklog"]["items"][0]["providerHints"] == ["arxiv_api", "openalex", "github_repos"]
    assert "paper_or_preprint" in payload["explorationBacklog"]["items"][0]["evidenceExpectations"]
    assert "research_invention" in payload["explorationBacklog"]["items"][0]["outputRoutes"]
    assert any(item["title"] == "world model paper lineage" for item in payload["hero"]["actionQueue"])
    assert any(item["title"] == "World model intervention smoke test" for item in payload["hero"]["actionQueue"])
    assert "world model paper lineage" in html_text


def test_webui_exposes_source_universe_coverage_api_and_action_queue(tmp_path: Path) -> None:
    preview_v2_dir = tmp_path / "docs" / "ui-previews-v2"
    preview_v2_dir.mkdir(parents=True)
    (preview_v2_dir / "index.html").write_text(
        "<!doctype html><html><body><!--SERVER_DATA--><div data-action-queue></div></body></html>",
        encoding="utf-8",
    )
    run_dir = tmp_path / "artifacts" / "runs" / "2026-06-18" / "source_universe_webui"
    run_dir.mkdir(parents=True)
    (run_dir / "summary.json").write_text(
        json.dumps({"run_id": "source_universe_webui", "status": "passed"}, ensure_ascii=False),
        encoding="utf-8",
    )
    (run_dir / "trace.jsonl").write_text('{"event":"run.finished"}\n', encoding="utf-8")
    init_sqlite(run_dir / "run.sqlite")
    deployment_dir = tmp_path / "artifacts" / "deployment"
    deployment_dir.mkdir(parents=True)
    (deployment_dir / "source-universe-registry-gap-20260618T000000Z.json").write_text(
        json.dumps(
            {
                "status": "pass",
                "seedSourceCount": 65,
                "registrySourceCount": 62,
                "missingRegistrySourceCount": 2,
                "reportedMissingSourceCount": 2,
                "opportunityMissingSourceCount": 1,
                "missingSources": [
                    {
                        "id": "src_anthropic_context_engineering",
                        "name": "Anthropic Effective Context Engineering",
                        "type": "developer_platform",
                        "platform": "anthropic",
                        "url": "https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents",
                        "domainId": "domain_ai_tools_infrastructure_runtime",
                        "familyId": "research_harness_and_context_engineering_corpus",
                        "taskType": "methodology_backfill",
                    },
                    {
                        "id": "src_apple_developer_news",
                        "name": "Apple Developer News",
                        "type": "developer_events",
                        "platform": "apple_developer",
                        "url": "https://developer.apple.com/news/",
                        "domainId": "domain_developer_opportunities",
                        "familyId": "student_competitions_grants",
                        "taskType": "opportunity_search",
                    },
                ],
                "proposal": {
                    "type": "source_registry_promotion_proposal",
                    "status": "candidate",
                    "recommendedAction": "Review missingSources and promote high-trust official/direct sources into config/sources-registry.yaml.",
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    promotion_dir = tmp_path / "artifacts" / "evolution" / "source-registry-promotions"
    promotion_dir.mkdir(parents=True)
    (promotion_dir / "source_registry_promotion_test-20260618T000001Z.json").write_text(
        json.dumps(
            {
                "status": "proposal",
                "targetType": "source_registry_entries",
                "proposalId": "source_registry_promotion_test",
                "requiresHumanApproval": True,
                "activationAllowed": False,
                "productionMutationAllowed": False,
                "summary": {
                    "candidateEntryCount": 2,
                    "opportunityMissingSourceCount": 1,
                    "priorityCounts": {"p0": 1, "p1": 1},
                },
                "candidateEntries": [
                    {
                        "id": "src_anthropic_context_engineering",
                        "name": "Anthropic Effective Context Engineering",
                        "type": "developer_platform",
                        "platform": "web",
                        "url": "https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents",
                        "status": "candidate",
                        "tier": "p1",
                        "collector": "source_coverage",
                        "branches": ["research_intelligence"],
                    },
                    {
                        "id": "src_apple_developer_news",
                        "name": "Apple Developer News",
                        "type": "developer_events",
                        "platform": "web",
                        "url": "https://developer.apple.com/news/",
                        "status": "candidate",
                        "tier": "p0",
                        "collector": "source_coverage",
                        "branches": ["opportunity_watch"],
                    },
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (deployment_dir / "source-registry-promotion-smoke-20260618T000002Z.json").write_text(
        json.dumps(
            {
                "status": "pass",
                "proposalId": "source_registry_promotion_test",
                "dryRun": True,
                "sourceIds": ["src_anthropic_context_engineering", "src_apple_developer_news"],
                "missingRuntimeSourceIds": [],
                "coverage": {
                    "source_count": 2,
                    "source_type_count": 2,
                    "failed_source_count": 0,
                },
                "checks": {
                    "proposal_available": True,
                    "runtime_sources_found": True,
                    "requires_human_approval": True,
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (deployment_dir / "source-registry-promotion-apply-20260618T000003Z.json").write_text(
        json.dumps(
            {
                "status": "pass",
                "proposalId": "source_registry_promotion_test",
                "execute": False,
                "applied": False,
                "candidateEntryCount": 1,
                "skippedExistingCount": 1,
                "checks": {
                    "approval_note_present": True,
                    "no_active_entries": True,
                },
                "candidateEntries": [
                    {
                        "id": "src_apple_developer_news",
                        "name": "Apple Developer News",
                        "type": "developer_events",
                        "platform": "web",
                        "url": "https://developer.apple.com/news/",
                        "status": "candidate",
                        "tier": 1,
                        "collector": "source_coverage",
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    task_payload = {
        "generated_by": "source_universe.plan",
        "domain_id": "domain_ai_tools_infrastructure_runtime",
        "domain_title": "AI tools, runtime, infra releases, and developer ecosystems",
        "family_id": "agent_runtime_release_channels",
        "family_title": "Agent runtime, coding agent, and harness release channels",
        "research_task_spec": {
            "domain_id": "domain_ai_tools_infrastructure_runtime",
            "family_id": "agent_runtime_release_channels",
            "provider_hints": ["brave_web", "github_repos", "arxiv_api"],
            "evidence_expectations": ["primary_author_artifact", "repo_or_code", "transferable_workflow"],
            "output_routes": ["topic_backfill", "people_graph", "research_invention", "experiment_blueprints"],
        },
    }
    source_payload = {
        "source_universe": {
            "domain_id": "domain_ai_tools_infrastructure_runtime",
            "family_id": "agent_runtime_release_channels",
            "rationale": "Track agent runtime release channels.",
        }
    }
    with sqlite3.connect(run_dir / "run.sqlite") as conn:
        conn.execute(
            """
            INSERT INTO research_topics (id, title, status, priority, raw_json, created_at, updated_at)
            VALUES ('topic_ai_tools_runtime', 'AI tools runtime', 'active', 'p0', '{}', 'now', 'now')
            """
        )
        conn.execute(
            """
            INSERT INTO sources (id, name, type, platform, status, tier, parent_person_id, collector, raw_json)
            VALUES ('src_openai_codex_docs', 'OpenAI Codex Docs', 'developer_platform',
                    'web', 'candidate', 2, NULL, 'source_universe_discovery', ?)
            """,
            (json.dumps(source_payload, ensure_ascii=False),),
        )
        conn.execute(
            """
            INSERT INTO exploration_tasks
              (id, topic_id, parent_hypothesis_id, task_type, status, priority, privacy_scope,
               query, rationale, task_json, created_at, updated_at)
            VALUES ('task_source_universe_runtime', 'topic_ai_tools_runtime', NULL,
                    'methodology_backfill', 'queued', 'p0', 'public',
                    'OpenAI Codex Claude Code Gemini CLI agent SDK release notes',
                    'Track agent runtime and harness releases.', ?, 'now', 'now')
            """,
            (json.dumps(task_payload, ensure_ascii=False),),
        )
        conn.commit()

    server = GetInfoWebServer(("127.0.0.1", 0), tmp_path)
    thread = _start_server(server)
    try:
        payload = server._build_ui_payload({})
        port = server.server_address[1]
        status, api_payload = _read_json_url(f"http://127.0.0.1:{port}/api/source-universe")
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()

    assert status == 200
    assert payload["counts"]["source_universe_tasks"] == "1"
    assert payload["counts"]["source_universe_families"] == "1"
    assert payload["sourceUniverse"]["counts"]["tasks"] == 1
    assert payload["sourceUniverse"]["counts"]["seedSources"] == 1
    assert payload["sourceUniverse"]["counts"]["methodologyTasks"] == 1
    assert payload["sourceUniverse"]["registryGap"]["missingRegistrySourceCount"] == 2
    assert payload["sourceUniverse"]["registryGap"]["opportunityMissingSourceCount"] == 1
    assert payload["sourceUniverse"]["registryGap"]["proposalType"] == "source_registry_promotion_proposal"
    assert payload["sourceUniverse"]["registryPromotion"]["status"] == "proposal"
    assert payload["sourceUniverse"]["registryPromotion"]["candidateEntryCount"] == 2
    assert payload["sourceUniverse"]["registryPromotion"]["requiresHumanApproval"] is True
    assert payload["sourceUniverse"]["registryPromotion"]["activationAllowed"] is False
    assert payload["sourceUniverse"]["registryPromotion"]["items"][1]["id"] == "src_apple_developer_news"
    assert payload["sourceUniverse"]["registryPromotionSmoke"]["status"] == "pass"
    assert payload["sourceUniverse"]["registryPromotionSmoke"]["sourceCount"] == 2
    assert payload["sourceUniverse"]["registryPromotionSmoke"]["dryRun"] is True
    assert payload["sourceUniverse"]["registryPromotionApply"]["status"] == "pass"
    assert payload["sourceUniverse"]["registryPromotionApply"]["applied"] is False
    assert payload["sourceUniverse"]["registryPromotionApply"]["items"][0]["id"] == "src_apple_developer_news"
    assert payload["sourceUniverse"]["registryGap"]["items"][0]["id"] == "src_anthropic_context_engineering"
    assert payload["sourceUniverse"]["items"][0]["familyId"] == "agent_runtime_release_channels"
    assert "research_invention" in payload["sourceUniverse"]["items"][0]["outputRoutes"]
    assert "github_repos" in api_payload["providerCounts"]
    assert api_payload["domainCounts"]["domain_ai_tools_infrastructure_runtime"] == 1
    assert api_payload["sourceDomainCounts"]["domain_ai_tools_infrastructure_runtime"] == 1
    assert api_payload["registryGap"]["items"][1]["id"] == "src_apple_developer_news"
    assert api_payload["registryGap"]["recommendedAction"].startswith("Review missingSources")
    assert api_payload["registryPromotion"]["priorityCounts"]["p0"] == 1
    assert api_payload["registryPromotion"]["items"][0]["status"] == "candidate"
    assert api_payload["registryPromotionSmoke"]["checks"]["runtime_sources_found"] is True
    assert api_payload["registryPromotionApply"]["checks"]["no_active_entries"] is True
    assert any(
        item["title"] == "OpenAI Codex Claude Code Gemini CLI agent SDK release notes"
        for item in payload["hero"]["actionQueue"]
    )


def test_webui_exposes_research_blackboard_api_and_action_queue(tmp_path: Path) -> None:
    preview_v2_dir = tmp_path / "docs" / "ui-previews-v2"
    preview_v2_dir.mkdir(parents=True)
    (preview_v2_dir / "index.html").write_text(
        "<!doctype html><html><body><!--SERVER_DATA--><div data-action-queue></div></body></html>",
        encoding="utf-8",
    )
    run_dir = tmp_path / "artifacts" / "runs" / "2026-06-18" / "blackboard_webui"
    run_dir.mkdir(parents=True)
    (run_dir / "summary.json").write_text(
        json.dumps({"run_id": "blackboard_webui", "status": "passed"}, ensure_ascii=False),
        encoding="utf-8",
    )
    (run_dir / "trace.jsonl").write_text('{"event":"run.finished"}\n', encoding="utf-8")
    init_sqlite(run_dir / "run.sqlite")
    (run_dir / "research-blackboard.json").write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "status": "pass",
                "run_id": "blackboard_webui",
                "summary": {
                    "topic_count": 1,
                    "unresolved_question_count": 2,
                    "next_action_count": 1,
                    "needs_context_count": 1,
                },
                "topics": [
                    {
                        "topic_id": "topic_autoresearch",
                        "title": "Autoresearch methodology",
                        "priority": "p0",
                        "memory_state": "needs_more_context",
                        "activation": {"score": 92, "state": "firing"},
                        "evidence_count": 2,
                        "source_coverage": {"distinct_source_count": 1},
                        "documents": {"chunk_count": 0},
                        "unresolved_questions": [
                            "missing_source_document_chunks",
                            "too_few_distinct_sources",
                        ],
                        "next_actions": [
                            {
                                "kind": "exploration_task",
                                "id": "task_auto",
                                "title": "autoresearch official papers code benchmark",
                                "status": "queued",
                                "priority": "p0",
                            }
                        ],
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    server = GetInfoWebServer(("127.0.0.1", 0), tmp_path)
    port = server.server_port
    thread = _start_server(server)
    try:
        payload = server._build_ui_payload({})
        status, api_payload = _read_json_url(f"http://127.0.0.1:{port}/api/research-blackboard")
        html_text = server.render_unified_app({}).decode("utf-8")
    finally:
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()

    assert status == 200
    assert payload["researchBlackboard"]["available"] is True
    assert payload["researchBlackboard"]["summary"]["topic_count"] == 1
    assert payload["researchBlackboard"]["topics"][0]["memoryState"] == "needs_more_context"
    assert payload["researchBlackboard"]["topics"][0]["documentChunkCount"] == 0
    assert payload["researchBlackboard"]["unresolvedQuestions"][0]["question"] == "missing_source_document_chunks"
    assert payload["researchBlackboard"]["nextActions"][0]["kind"] == "exploration_task"
    assert payload["counts"]["blackboard_topics"] == "1"
    assert payload["counts"]["blackboard_questions"] == "2"
    assert api_payload["nextActions"][0]["title"] == "autoresearch official papers code benchmark"
    assert any(item["title"] == "autoresearch official papers code benchmark" for item in payload["hero"]["actionQueue"])
    assert "autoresearch official papers code benchmark" in html_text


def test_webui_exposes_source_gap_api_and_prioritizes_action_queue(tmp_path: Path) -> None:
    preview_v2_dir = tmp_path / "docs" / "ui-previews-v2"
    preview_v2_dir.mkdir(parents=True)
    (preview_v2_dir / "index.html").write_text(
        "<!doctype html><html><body><!--SERVER_DATA--><div data-action-queue></div></body></html>",
        encoding="utf-8",
    )
    run_dir = tmp_path / "artifacts" / "runs" / "2026-06-18" / "source_gap_webui"
    run_dir.mkdir(parents=True)
    (run_dir / "summary.json").write_text(
        json.dumps({"run_id": "source_gap_webui", "status": "passed"}, ensure_ascii=False),
        encoding="utf-8",
    )
    (run_dir / "trace.jsonl").write_text('{"event":"run.finished"}\n', encoding="utf-8")
    init_sqlite(run_dir / "run.sqlite")
    with sqlite3.connect(run_dir / "run.sqlite") as conn:
        conn.execute(
            """
            INSERT INTO research_topics (id, title, status, priority, raw_json, created_at, updated_at)
            VALUES ('topic_source_gap', 'Autoresearch methodology', 'active', 'p0', '{}', 'now', 'now')
            """
        )
        task_json = {
            "generated_by": "information_neurons.source_coverage_gap",
            "coverage": {
                "gaps": [
                    "too_few_distinct_sources",
                    "too_few_source_types",
                    "overweight_commentary_or_private_context",
                ],
                "diversity_score": 0.27,
                "distinct_source_count": 1,
                "distinct_source_type_count": 1,
                "distinct_platform_count": 1,
            },
            "research_task_spec": {
                "provider_hints": ["brave_web", "arxiv_api", "openalex", "github_repos"],
                "evidence_expectations": [
                    "official_or_primary_source",
                    "paper_or_preprint",
                    "code_or_dataset",
                    "author_or_lab_signal",
                    "market_policy_or_opportunity_signal",
                ],
                "output_routes": ["source_discovery", "topic_backfill", "opportunity_watch"],
            },
        }
        conn.execute(
            """
            INSERT INTO exploration_tasks
              (id, topic_id, parent_hypothesis_id, task_type, status, priority, privacy_scope,
               query, rationale, task_json, created_at, updated_at)
            VALUES ('task_source_gap_webui', 'topic_source_gap', NULL, 'source_universe_gap_expansion',
                    'queued', 'p0', 'public',
                    'autoresearch methodology official papers code policy opportunity',
                    'Activated information neuron has narrow source coverage.', ?, 'now', 'now')
            """,
            (json.dumps(task_json, ensure_ascii=False),),
        )
        conn.commit()

    server = GetInfoWebServer(("127.0.0.1", 0), tmp_path)
    thread = _start_server(server)
    try:
        payload = server._build_ui_payload({})
        port = server.server_address[1]
        status, api_payload = _read_json_url(f"http://127.0.0.1:{port}/api/source-gaps")
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()

    assert status == 200
    assert payload["counts"]["source_gaps"] == "1"
    assert payload["sourceGaps"]["counts"]["queued"] == 1
    assert payload["sourceGaps"]["items"][0]["title"] == "autoresearch methodology official papers code policy opportunity"
    assert payload["sourceGaps"]["items"][0]["distinctSourceCount"] == 1
    assert "too_few_distinct_sources" in payload["sourceGaps"]["items"][0]["coverageGaps"]
    assert "paper_or_preprint" in payload["sourceGaps"]["items"][0]["evidenceExpectations"]
    assert payload["hero"]["actionQueue"][0]["title"] == "autoresearch methodology official papers code policy opportunity"
    assert api_payload["items"][0]["providerHints"] == ["brave_web", "arxiv_api", "openalex", "github_repos"]


def test_render_unified_app_reads_runtime_state_without_run_capsule(tmp_path: Path, monkeypatch) -> None:
    runtime = tmp_path / "runtime"
    runtime_state_db = runtime / "data" / "runtime.sqlite"
    preview_v2_dir = tmp_path / "docs" / "ui-previews-v2"
    preview_v2_dir.mkdir(parents=True)
    (preview_v2_dir / "index.html").write_text(
        "<!doctype html><html><body><!--SERVER_DATA--><div data-action-queue></div></body></html>",
        encoding="utf-8",
    )
    init_sqlite(runtime_state_db)
    with sqlite3.connect(runtime_state_db) as conn:
        conn.execute(
            """
            INSERT INTO research_topics (id, title, status, priority, raw_json, created_at, updated_at)
            VALUES ('topic_runtime_ui', 'Runtime State UI', 'active', 'p0', '{}', 'now', 'now')
            """
        )
        conn.execute(
            """
            INSERT INTO exploration_tasks
              (id, topic_id, parent_hypothesis_id, task_type, status, priority, privacy_scope,
               query, rationale, task_json, created_at, updated_at)
            VALUES ('task_runtime_ui', 'topic_runtime_ui', NULL, 'expert_corpus_backfill',
                    'queued', 'p0', 'public', 'runtime state visible backlog',
                    'Show long-lived backlog even before a run capsule exists.', '{}', 'now', 'now')
            """
        )
        conn.commit()
    monkeypatch.setenv("GETINFO_RUNTIME_PROFILE", "vps_public")
    monkeypatch.setenv("GETINFO_HOME", str(runtime))
    monkeypatch.setenv("GETINFO_RUNTIME_STATE_DB", str(runtime_state_db))

    server = GetInfoWebServer(("127.0.0.1", 0), tmp_path)
    try:
        payload = server._build_ui_payload({})
        html_text = server.render_unified_app({}).decode("utf-8")
    finally:
        server.server_close()

    assert payload["runs"]["items"] == []
    assert payload["explorationBacklog"]["counts"]["queued"] == 1
    assert payload["explorationBacklog"]["items"][0]["title"] == "runtime state visible backlog"
    assert "runtime state visible backlog" in html_text


def test_webui_exposes_opportunity_watch_api_and_action_queue(tmp_path: Path, monkeypatch) -> None:
    runtime = tmp_path / "runtime"
    runtime_state_db = runtime / "data" / "runtime.sqlite"
    init_sqlite(runtime_state_db)
    with sqlite3.connect(runtime_state_db) as conn:
        conn.execute(
            """
            INSERT INTO sources (id, name, type, platform, status, tier, parent_person_id, collector, raw_json)
            VALUES ('src_dev_grants', 'AI Developer Grants', 'developer_events', 'web',
                    'active', 1, NULL, 'source_coverage', '{}')
            """
        )
        conn.execute(
            """
            INSERT INTO raw_events (id, source_id, url, title, fetched_at, provenance_json, raw_json)
            VALUES ('raw_opportunity_1', 'src_dev_grants',
                    'https://example.com/student-ai-grant',
                    'Student AI Grant applications open', 'now',
                    '{"source_type": "developer_events"}', '{}')
            """
        )
        normalized = {
            "title": "Student AI Grant applications open",
            "summary": "Students can apply for free credits before the deadline.",
            "section": "opportunity_watch",
            "source_type": "developer_events",
            "opportunity": {
                "is_opportunity": True,
                "action_type": "grant_or_fellowship",
                "urgency": "high",
                "action_required": True,
                "eligibility": ["students", "developers"],
                "benefits": ["credits", "funding"],
                "keyword_hits": ["student", "apply", "credits", "deadline"],
                "deadline_text": "deadline June 30",
                "opportunity_score": 100,
            },
        }
        conn.execute(
            """
            INSERT INTO normalized_events (id, raw_event_id, canonical_url, fingerprint, normalized_json)
            VALUES ('norm_opportunity_1', 'raw_opportunity_1',
                    'https://example.com/student-ai-grant', 'fp_opportunity_1', ?)
            """,
            (json.dumps(normalized, ensure_ascii=False),),
        )
        conn.execute(
            """
            INSERT INTO candidate_items
              (id, candidate_type, ref_type, ref_id, fingerprint, status, priority,
               evidence_json, evidence_count, first_seen_at, last_seen_at)
            VALUES ('cand_opportunity_1', 'event', 'normalized_event', 'norm_opportunity_1',
                    'candidate_fp_opportunity_1', 'shortlisted', 'p0',
                    '{"title": "Student AI Grant applications open"}', 1, 'now', 'now')
            """
        )
        conn.execute(
            """
            INSERT INTO signal_scores
              (id, candidate_id, run_id, algorithm_version, features_json, final_score,
               noise_penalty, llm_adjustment, llm_review_json, explanation, status, created_at)
            VALUES ('score_opportunity_1', 'cand_opportunity_1', 'run_opportunity',
                    'signal_ranker_v1', '{}', 88.5, 0, 0, NULL,
                    'High actionability opportunity.', 'accepted', 'now')
            """
        )
        conn.execute(
            """
            INSERT INTO research_topics (id, title, status, priority, raw_json, created_at, updated_at)
            VALUES ('topic_developer_opportunities', 'Developer opportunities', 'active', 'p0', '{}', 'now', 'now')
            """
        )
        task_payload = {
            "generated_by": "source_universe.plan",
            "domain_id": "domain_developer_opportunities",
            "domain_title": "Developer platforms, competitions, grants, and student opportunities",
            "family_id": "student_competitions_grants",
            "family_title": "Student competitions, grants, awards",
            "research_task_spec": {
                "domain_id": "domain_developer_opportunities",
                "family_id": "student_competitions_grants",
                "provider_hints": ["brave_web", "hn_algolia", "github_repos"],
                "evidence_expectations": [
                    "official_or_direct_program_page",
                    "deadline_or_application_window",
                    "eligibility",
                    "benefit_or_prize",
                    "action_url",
                ],
                "output_routes": ["opportunity_watch", "learning_action_queue", "source_discovery"],
            },
        }
        conn.execute(
            """
            INSERT INTO exploration_tasks
              (id, topic_id, parent_hypothesis_id, task_type, status, priority, privacy_scope,
               query, rationale, task_json, created_at, updated_at)
            VALUES ('task_opportunity_student_competition',
                    'topic_developer_opportunities', NULL, 'deadline_opportunity_monitor',
                    'queued', 'p0', 'public',
                    'Apple developer student challenge AI hackathon university prize application',
                    'Track actionable student developer opportunities.', ?, 'now', 'now')
            """,
            (json.dumps(task_payload, ensure_ascii=False),),
        )
        conn.commit()

    monkeypatch.setenv("GETINFO_RUNTIME_PROFILE", "vps_public")
    monkeypatch.setenv("GETINFO_HOME", str(runtime))
    monkeypatch.setenv("GETINFO_RUNTIME_STATE_DB", str(runtime_state_db))

    server = GetInfoWebServer(("127.0.0.1", 0), tmp_path)
    thread = _start_server(server)
    try:
        payload = server._build_ui_payload({})
        port = server.server_address[1]
        status, api_payload = _read_json_url(f"http://127.0.0.1:{port}/api/opportunity-watch")
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()

    assert status == 200
    assert payload["counts"]["opportunity_watch"] == "1"
    assert payload["opportunityWatch"]["counts"]["total"] == 1
    assert payload["opportunityWatch"]["counts"]["studentRelevant"] == 1
    assert payload["opportunityWatch"]["counts"]["creditsOrFunding"] == 1
    assert payload["opportunityWatch"]["counts"]["plannedTasks"] == 1
    assert payload["opportunityWatch"]["counts"]["queuedPlannedTasks"] == 1
    assert payload["opportunityWatch"]["counts"]["plannedFamilies"] == 1
    assert payload["opportunityWatch"]["items"][0]["actionType"] == "grant_or_fellowship"
    assert payload["opportunityWatch"]["items"][0]["deadlineText"] == "deadline June 30"
    assert payload["opportunityWatch"]["plannedItems"][0]["familyId"] == "student_competitions_grants"
    assert "deadline_or_application_window" in payload["opportunityWatch"]["plannedItems"][0]["evidenceExpectations"]
    assert any(
        item["title"] == "Apple developer student challenge AI hackathon university prize application"
        for item in payload["hero"]["actionQueue"]
    )
    assert api_payload["items"][0]["sourceName"] == "AI Developer Grants"
    assert api_payload["items"][0]["score"] == 88
    assert api_payload["plannedItems"][0]["sourceType"] == "planned_opportunity_search"


def test_opportunity_watch_prefers_concrete_event_lifecycle(tmp_path: Path) -> None:
    db = tmp_path / "runtime.sqlite"
    init_sqlite(db)
    with sqlite3.connect(db) as conn:
        conn.execute(
            """
            INSERT INTO opportunity_events
              (id, normalized_event_id, source_id, origin_run_id, last_seen_run_id,
               canonical_url, official_url, action_url, title, organizer, event_type,
               lifecycle_status, verification_status, application_open_at, deadline_at,
               deadline_timezone, event_start_at, event_end_at, eligibility_json,
               benefits_json, deliverables_json, evidence_ids_json, source_urls_json,
               uncertainty_json, content_fingerprint, event_json, first_seen_at,
               last_seen_at, next_check_at, updated_at)
            VALUES ('opp_webui', 'norm_webui', 'src_webui', 'run_webui', 'run_webui',
                    'https://example.test/challenge', 'https://example.test/challenge',
                    'https://example.test/challenge/apply', 'AI Systems Challenge',
                    'Example Lab', 'research_competition', 'open', 'verified', NULL,
                    '2026-09-01T23:59:00+00:00', 'UTC', NULL, NULL,
                    '{"student_required":true}', '["prize"]', '["system artifact"]',
                    '["chunk_webui"]', '["https://example.test/challenge"]', '[]',
                    'fp_webui', '{}', '2026-08-01T00:00:00+00:00',
                    '2026-08-01T00:00:00+00:00', '2026-08-04T00:00:00+00:00',
                    '2026-08-01T00:00:00+00:00')
            """
        )
        conn.execute(
            """
            INSERT INTO opportunity_matches
              (event_id, profile_id, eligibility_status, fit_score, fit_dimensions_json,
               matched_reasons_json, gaps_json, rationale, profile_snapshot_json, assessed_at)
            VALUES ('opp_webui', 'profile', 'eligible', 0.91, '{}',
                    '["student match"]', '[]', 'Strong fit', '{}',
                    '2026-08-01T00:00:00+00:00')
            """
        )
        conn.execute(
            """
            INSERT INTO opportunity_preparation_steps
              (id, event_id, sequence_no, phase, title, status, due_at, deliverable,
               dependency_ids_json, evidence_ids_json, step_json, created_at, updated_at)
            VALUES ('opp_step_webui', 'opp_webui', 1, 'eligibility',
                    'Confirm eligibility', 'planned', '2026-08-02T00:00:00+00:00',
                    'Eligibility record', '[]', '["chunk_webui"]', '{}',
                    '2026-08-01T00:00:00+00:00', '2026-08-01T00:00:00+00:00')
            """
        )
        conn.execute(
            """
            INSERT INTO opportunity_reminders
              (id, event_id, reminder_kind, remind_at, status, delivery_targets_json,
               reminder_json, created_at, updated_at)
            VALUES ('opp_reminder_webui', 'opp_webui', 'deadline_30d',
                    '2026-08-02T23:59:00+00:00', 'scheduled', '["dashboard"]', '{}',
                    '2026-08-01T00:00:00+00:00', '2026-08-01T00:00:00+00:00')
            """
        )
        conn.execute(
            """
            INSERT INTO opportunity_trackers
              (event_id, status, cadence_hours, source_urls_json, last_checked_at,
               next_check_at, last_fingerprint, change_state, tracker_json, updated_at)
            VALUES ('opp_webui', 'active', 72, '["https://example.test/challenge"]',
                    '2026-08-01T00:00:00+00:00', '2026-08-04T00:00:00+00:00',
                    'fp_webui', 'unchanged', '{}', '2026-08-01T00:00:00+00:00')
            """
        )
        conn.commit()

    payload = opportunity_watch_summary(db)

    assert payload["counts"]["concreteEvents"] == 1
    assert payload["counts"]["verifiedEvents"] == 1
    assert payload["counts"]["eligibleMatches"] == 1
    assert payload["counts"]["scheduledReminders"] == 1
    assert payload["counts"]["activeTrackers"] == 1
    assert payload["counts"]["actionRequired"] == 1
    assert payload["counts"]["studentRelevant"] == 1
    assert payload["counts"]["creditsOrFunding"] == 0
    item = payload["items"][0]
    assert item["eventId"] == "opp_webui"
    assert item["deadlineAt"] == "2026-09-01T23:59:00+00:00"
    assert item["verificationStatus"] == "verified"
    assert item["matchStatus"] == "eligible"
    assert item["fitScore"] == 0.91
    assert item["nextReminderAt"] == "2026-08-02T23:59:00+00:00"
    assert item["nextCheckAt"] == "2026-08-04T00:00:00+00:00"
    assert item["preparationSteps"][0]["title"] == "Confirm eligibility"


def test_webui_exposes_runtime_doctor_and_health_status(tmp_path: Path, monkeypatch) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    _write_healthy_runtime(runtime)
    monkeypatch.setenv("GETINFO_RUNTIME_PROFILE", "vps_public")
    monkeypatch.setenv("GETINFO_HOME", str(runtime))
    monkeypatch.setenv("GETINFO_REPORT_ROOT", str(runtime / "artifacts" / "reports"))
    monkeypatch.setenv("GETINFO_ARTIFACT_ROOT", str(runtime / "artifacts" / "runs"))

    server = GetInfoWebServer(("127.0.0.1", 0), repo)
    try:
        payload = server._build_ui_payload({})
        dashboard = server.render_dashboard().decode("utf-8")
        unified = server.render_unified_app({}).decode("utf-8")
    finally:
        server.server_close()

    assert payload["runtimeDoctor"]["deployment"]["status"] == "pass"
    assert payload["runtimeDoctor"]["health"]["status"] == "pass"
    assert payload["runtimeDoctor"]["health"]["failedChecks"] == []
    assert "Runtime Doctor" in dashboard
    assert "Health Mode" in dashboard
    assert "Runtime Doctor" in unified
    assert "data-runtime-doctor-health-status" in unified
    assert "pass" in dashboard


def test_webui_exposes_ops_feed_from_health_and_report_notifications(tmp_path: Path, monkeypatch) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    _write_healthy_runtime(runtime)
    health_dir = runtime / "artifacts" / "health"
    notification_dir = runtime / "artifacts" / "notifications"
    runtime_repair_dir = runtime / "artifacts" / "evolution" / "runtime-repairs"
    health_dir.mkdir(parents=True)
    notification_dir.mkdir(parents=True)
    runtime_repair_dir.mkdir(parents=True)
    (health_dir / "health-20260612T010203Z.json").write_text(
        json.dumps(
            {
                "status": "fail",
                "timestamp": "20260612T010203Z",
                "artifact_path": str(health_dir / "health-20260612T010203Z.json"),
                "failedChecks": [{"id": "health.latest_report", "reason": "no report found"}],
                "autopilot": {
                    "status": "pass",
                    "summary": {"automatedCount": 11, "failedCount": 0, "manualCount": 3, "scheduleCount": 14},
                },
                "repairProposals": {"status": "proposal_created", "proposalCount": 1},
                "notification": {"status": "sent"},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (health_dir / "health-monitor-state.json").write_text(
        json.dumps({"last_status": "pass"}, ensure_ascii=False),
        encoding="utf-8",
    )
    (notification_dir / "report-20260612T020304Z.json").write_text(
        json.dumps(
            {
                "status": "ready",
                "timestamp": "20260612T020304Z",
                "artifact_path": str(notification_dir / "report-20260612T020304Z.json"),
                "report": {
                    "title": "AI Daily Brief — 2026-06-12",
                    "relative_path": "2026-06-12/ai-daily-brief.md",
                    "path": str(runtime / "artifacts" / "reports" / "2026-06-12" / "ai-daily-brief.md"),
                },
                "notification": {"status": "skipped_duplicate"},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (notification_dir / "report-notifier-state.json").write_text(
        json.dumps({"last_report_fingerprint": "abc"}, ensure_ascii=False),
        encoding="utf-8",
    )
    (notification_dir / "provider-blocker-20260612T030405Z.json").write_text(
        json.dumps(
            {
                "status": "blocked",
                "timestamp": "20260612T030405Z",
                "blocker": {
                    "blocked": True,
                    "recommendedProvider": "vertex_gemini",
                    "readinessStatus": "fail",
                    "watcherAction": "handoff_blocked",
                },
                "notification": {"status": "sent"},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (notification_dir / "provider-blocker-notifier-state.json").write_text(
        json.dumps({"last_blocker_fingerprint": "abc"}, ensure_ascii=False),
        encoding="utf-8",
    )
    (runtime_repair_dir / "runtime_health_repair_test.json").write_text(
        json.dumps(
            {
                "status": "proposal",
                "targetType": "runtime_health_repair",
                "proposalId": "runtime_health_repair_test",
                "createdAt": "2026-06-12T01:02:03Z",
                "requiresHumanApproval": True,
                "activationAllowed": False,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("GETINFO_RUNTIME_PROFILE", "vps_public")
    monkeypatch.setenv("GETINFO_HOME", str(runtime))
    monkeypatch.setenv("GETINFO_REPORT_ROOT", str(runtime / "artifacts" / "reports"))
    monkeypatch.setenv("GETINFO_ARTIFACT_ROOT", str(runtime / "artifacts" / "runs"))

    server = GetInfoWebServer(("127.0.0.1", 0), repo)
    try:
        payload = server._build_ui_payload({})
        unified = server.render_unified_app({}).decode("utf-8")
    finally:
        server.server_close()

    report_items = [item for item in payload["opsFeed"]["items"] if item["kind"] == "report_notification"]
    health_items = [item for item in payload["opsFeed"]["items"] if item["kind"] == "runtime_health"]
    provider_items = [item for item in payload["opsFeed"]["items"] if item["kind"] == "provider_blocker_notification"]
    assert report_items[0]["title"] == "AI Daily Brief — 2026-06-12"
    assert health_items[0]["status"] == "fail"
    assert "health.latest_report" in health_items[0]["note"]
    assert health_items[0]["autopilotStatus"] == "pass"
    assert health_items[0]["autopilotSummary"]["automatedCount"] == 11
    assert health_items[0]["repairProposalCount"] == 1
    assert provider_items[0]["recommendedProvider"] == "vertex_gemini"
    assert all("state" not in item["path"] for item in payload["opsFeed"]["items"])
    assert payload["selfEvolution"]["artifactCounts"]["runtime-repairs"] == 1
    assert payload["selfEvolution"]["items"][0]["targetType"] == "runtime_health_repair"
    assert "data-ops-feed" in unified
    assert "AI Daily Brief — 2026-06-12" in unified


def test_ops_feed_api_returns_machine_readable_ops_events(tmp_path: Path, monkeypatch) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    _write_healthy_runtime(runtime)
    notification_dir = runtime / "artifacts" / "notifications"
    notification_dir.mkdir(parents=True)
    (notification_dir / "report-20260612T020304Z.json").write_text(
        json.dumps(
            {
                "status": "ready",
                "timestamp": "20260612T020304Z",
                "report": {
                    "title": "AI Daily Brief — 2026-06-12",
                    "relative_path": "2026-06-12/ai-daily-brief.md",
                },
                "notification": {"status": "sent"},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (notification_dir / "report-notifier-state.json").write_text(
        json.dumps({"last_report_fingerprint": "abc"}, ensure_ascii=False),
        encoding="utf-8",
    )
    (notification_dir / "provider-blocker-20260612T030405Z.json").write_text(
        json.dumps(
            {
                "status": "blocked",
                "timestamp": "20260612T030405Z",
                "blocker": {
                    "blocked": True,
                    "recommendedProvider": "vertex_gemini",
                    "readinessStatus": "fail",
                    "watcherAction": "handoff_blocked",
                },
                "notification": {"status": "sent"},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (notification_dir / "provider-blocker-notifier-state.json").write_text(
        json.dumps({"last_blocker_fingerprint": "abc"}, ensure_ascii=False),
        encoding="utf-8",
    )
    monkeypatch.setenv("GETINFO_RUNTIME_PROFILE", "vps_public")
    monkeypatch.setenv("GETINFO_HOME", str(runtime))
    monkeypatch.setenv("GETINFO_REPORT_ROOT", str(runtime / "artifacts" / "reports"))
    monkeypatch.setenv("GETINFO_ARTIFACT_ROOT", str(runtime / "artifacts" / "runs"))

    monkeypatch.setenv("GETINFO_REPORT_ROOT", str(runtime / "artifacts" / "reports"))
    monkeypatch.setenv("GETINFO_ARTIFACT_ROOT", str(runtime / "artifacts" / "runs"))

    server = GetInfoWebServer(("127.0.0.1", 0), repo)
    thread = _start_server(server)
    try:
        port = server.server_address[1]
        status, payload = _read_json_url(f"http://127.0.0.1:{port}/api/ops-feed")
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()

    assert status == 200
    kinds = [item["kind"] for item in payload["items"]]
    assert "report_notification" in kinds
    assert "provider_blocker_notification" in kinds
    assert all("state" not in item["path"] for item in payload["items"])
    provider_items = [item for item in payload["items"] if item["kind"] == "provider_blocker_notification"]
    assert provider_items[0]["recommendedProvider"] == "vertex_gemini"
    assert provider_items[0]["notificationStatus"] == "sent"


def test_webui_exposes_goal_loop_progress_in_payload_and_api(tmp_path: Path, monkeypatch) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    (repo / "config").mkdir(parents=True)
    (repo / "docs").mkdir(parents=True)
    (repo / "src").mkdir(parents=True)
    (repo / "docs" / "ready.md").write_text("# ready\n", encoding="utf-8")
    (repo / "config" / "goal-loop.yaml").write_text(
        json.dumps(
            {
                "goal_id": "webui_goal_loop_test",
                "status_levels": [
                    "planned",
                    "scaffolded",
                    "implemented",
                    "tested",
                    "exercised_end_to_end",
                    "production_ready",
                ],
                "dimensions": [
                    {
                        "id": "ready_dimension",
                        "label": "Ready Dimension",
                        "priority": "P0",
                        "target_status": "production_ready",
                        "phase_gates": {
                            "scaffolded": [{"id": "ready_doc", "kind": "path_exists", "path": "docs/ready.md"}],
                            "implemented": [{"id": "ready_impl", "kind": "path_exists", "path": "docs/ready.md"}],
                            "tested": [{"id": "ready_test", "kind": "path_exists", "path": "docs/ready.md"}],
                            "exercised_end_to_end": [{"id": "ready_e2e", "kind": "path_exists", "path": "docs/ready.md"}],
                            "production_ready": [{"id": "ready_prod", "kind": "path_exists", "path": "docs/ready.md"}],
                        },
                    },
                    {
                        "id": "blocked_dimension",
                        "label": "Blocked Dimension",
                        "priority": "P0",
                        "target_status": "production_ready",
                        "phase_gates": {
                            "scaffolded": [{"id": "missing_doc", "kind": "path_exists", "path": "docs/missing.md"}],
                        },
                    },
                ],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    preview_v2_dir = repo / "docs" / "ui-previews-v2"
    preview_v2_dir.mkdir(parents=True)
    (preview_v2_dir / "index.html").write_text(
        "<!doctype html><html><body><!--SERVER_DATA--><div data-goal-loop></div></body></html>",
        encoding="utf-8",
    )
    monkeypatch.setenv("GETINFO_RUNTIME_PROFILE", "portable_pc")
    monkeypatch.setenv("GETINFO_HOME", str(runtime))

    server = GetInfoWebServer(("127.0.0.1", 0), repo)
    thread = _start_server(server)
    try:
        payload = server._build_ui_payload({})
        html_text = server.render_unified_app({}).decode("utf-8")
        port = server.server_address[1]
        status, api_payload = _read_json_url(f"http://127.0.0.1:{port}/api/goal-loop")
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()

    assert payload["goalLoop"]["status"] == "in_progress"
    assert payload["goalLoop"]["summary"]["dimension_count"] == 2
    assert payload["goalLoop"]["summary"]["complete_dimension_count"] == 1
    assert payload["goalLoop"]["summary"]["weakest_high_impact_dimension"] == "blocked_dimension"
    assert payload["goalLoop"]["dimensions"][0]["id"] == "ready_dimension"
    assert "Blocked Dimension" in html_text
    assert status == 200
    assert api_payload["goal_id"] == "webui_goal_loop_test"
    assert api_payload["summary"]["complete_dimension_count"] == 1


def test_dashboard_html_renders_goal_loop_summary(tmp_path: Path, monkeypatch) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    (repo / "config").mkdir(parents=True)
    (repo / "docs").mkdir(parents=True)
    (repo / "docs" / "ready.md").write_text("# ready\n", encoding="utf-8")
    (repo / "config" / "goal-loop.yaml").write_text(
        json.dumps(
            {
                "goal_id": "webui_goal_loop_test",
                "dimensions": [
                    {
                        "id": "ready_dimension",
                        "label": "Ready Dimension",
                        "priority": "P0",
                        "target_status": "production_ready",
                        "phase_gates": {
                            "scaffolded": [{"id": "ready_doc", "kind": "path_exists", "path": "docs/ready.md"}],
                            "implemented": [{"id": "ready_impl", "kind": "path_exists", "path": "docs/ready.md"}],
                            "tested": [{"id": "ready_test", "kind": "path_exists", "path": "docs/ready.md"}],
                            "exercised_end_to_end": [{"id": "ready_e2e", "kind": "path_exists", "path": "docs/ready.md"}],
                            "production_ready": [{"id": "ready_prod", "kind": "path_exists", "path": "docs/ready.md"}],
                        },
                    },
                    {
                        "id": "blocked_dimension",
                        "label": "Blocked Dimension",
                        "priority": "P0",
                        "target_status": "production_ready",
                        "phase_gates": {
                            "scaffolded": [{"id": "missing_doc", "kind": "path_exists", "path": "docs/missing.md"}],
                        },
                    },
                ],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("GETINFO_RUNTIME_PROFILE", "portable_pc")
    monkeypatch.setenv("GETINFO_HOME", str(runtime))

    server = GetInfoWebServer(("127.0.0.1", 0), repo)
    try:
        dashboard = server.render_dashboard().decode("utf-8")
    finally:
        server.server_close()

    assert "Goal Loop" in dashboard
    assert "1/2" in dashboard
    assert "Blocked Dimension" in dashboard
    assert "blocked_dimension" in dashboard


def test_webui_exposes_agent_traces_and_graph_changes(tmp_path: Path, monkeypatch) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    run_dir = runtime / "artifacts" / "runs" / "2026-06-13" / "intelligence_monitor_run"
    run_dir.mkdir(parents=True)
    (run_dir / "summary.json").write_text(
        json.dumps({"run_id": "intelligence_monitor_run", "status": "passed"}, ensure_ascii=False),
        encoding="utf-8",
    )
    (run_dir / "trace.jsonl").write_text('{"event":"run.finished"}\n', encoding="utf-8")
    (run_dir / "ai-agents.jsonl").write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "event": "ai_agent.completed",
                        "agent_id": "paper_research_agent",
                        "run_id": "intelligence_monitor_run",
                        "at": "2026-06-13T01:00:00Z",
                    }
                ),
                json.dumps(
                    {
                        "event": "ai_agent.skipped",
                        "agent_id": "market_finance_agent",
                        "run_id": "intelligence_monitor_run",
                        "at": "2026-06-13T01:00:01Z",
                    }
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (run_dir / "agent-quality-loop.jsonl").write_text(
        json.dumps(
            {
                "event": "agent_quality_loop.completed",
                "agent_id": "paper_research_agent",
                "run_id": "intelligence_monitor_run",
                "status": "pass",
                "score": 0.91,
                "at": "2026-06-13T01:00:02Z",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    (run_dir / "expert-lens-debate.json").write_text(
        json.dumps(
            {
                "status": "pass",
                "run_id": "intelligence_monitor_run",
                "lens_count": 4,
                "combined_experiment_count": 3,
                "provider_status": "ready",
                "blocked_reason": "",
            }
        ),
        encoding="utf-8",
    )
    init_sqlite(run_dir / "run.sqlite")
    with sqlite3.connect(run_dir / "run.sqlite") as conn:
        conn.execute(
            """
            INSERT INTO people (id, display_name, priority, status, trust_score, raw_json)
            VALUES ('person_a', 'Researcher A', 'P0', 'active', 90, '{}')
            """
        )
        conn.execute(
            """
            INSERT INTO people (id, display_name, priority, status, trust_score, raw_json)
            VALUES ('person_b', 'Researcher B', 'P1', 'active', 80, '{}')
            """
        )
        conn.execute(
            """
            INSERT INTO person_edges
              (id, from_person_id, to_person_id, edge_type, confidence, evidence, first_seen_at, last_seen_at)
            VALUES ('edge_people_1', 'person_a', 'person_b', 'mentions', 0.82,
                    'paper discussion', '2026-06-13T00:00:00Z', '2026-06-13T01:00:00Z')
            """
        )
        conn.execute(
            """
            INSERT INTO entities
              (id, entity_type, display_name, canonical_url, status, priority, trust_score,
               raw_json, created_at, updated_at)
            VALUES ('entity_a', 'paper', 'Paper A', 'https://example.com/a', 'active', 'P0', 85,
                    '{}', '2026-06-13T00:00:00Z', '2026-06-13T00:00:00Z')
            """
        )
        conn.execute(
            """
            INSERT INTO entities
              (id, entity_type, display_name, canonical_url, status, priority, trust_score,
               raw_json, created_at, updated_at)
            VALUES ('entity_b', 'lab', 'Lab B', 'https://example.com/b', 'active', 'P1', 82,
                    '{}', '2026-06-13T00:00:00Z', '2026-06-13T00:00:00Z')
            """
        )
        conn.execute(
            """
            INSERT INTO entity_edges
              (id, from_entity_id, to_entity_id, edge_type, confidence, evidence_url,
               evidence_event_id, raw_json, first_seen_at, last_seen_at)
            VALUES ('edge_entity_1', 'entity_a', 'entity_b', 'affiliation', 0.73,
                    'https://example.com/evidence', 'event_1', '{}',
                    '2026-06-13T00:00:00Z', '2026-06-13T01:00:00Z')
            """
        )
        conn.commit()
    monkeypatch.setenv("GETINFO_RUNTIME_PROFILE", "vps_public")
    monkeypatch.setenv("GETINFO_HOME", str(runtime))

    server = GetInfoWebServer(("127.0.0.1", 0), repo)
    thread = _start_server(server)
    try:
        payload = server._build_ui_payload({})
        dashboard = server.render_dashboard().decode("utf-8")
        port = server.server_address[1]
        status, api_payload = _read_json_url(f"http://127.0.0.1:{port}/api/intelligence-monitor")
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()

    assert payload["agentTraces"]["eventCounts"]["ai_agent.completed"] == 1
    assert payload["agentTraces"]["eventCounts"]["ai_agent.skipped"] == 1
    assert payload["agentTraces"]["qualityCounts"]["pass"] == 1
    assert payload["agentTraces"]["expertLens"]["pass"] == 1
    assert any(item["providerStatus"] == "ready" for item in payload["agentTraces"]["items"] if item["kind"] == "expert_lens")
    assert any(item["agentId"] == "paper_research_agent" for item in payload["agentTraces"]["items"])
    assert payload["graphChanges"]["personEdgeCounts"]["mentions"] == 1
    assert payload["graphChanges"]["entityEdgeCounts"]["affiliation"] == 1
    assert payload["graphChanges"]["items"][0]["fromLabel"] in {"Researcher A", "Paper A"}
    assert "Agent Traces" in dashboard
    assert "Graph Changes" in dashboard
    assert status == 200
    assert api_payload["agentTraces"]["eventCounts"]["ai_agent.completed"] == 1
    assert api_payload["graphChanges"]["entityEdgeCounts"]["affiliation"] == 1


def test_webui_exposes_source_monitor_coverage_and_failed_sources(tmp_path: Path, monkeypatch) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    run_dir = runtime / "artifacts" / "runs" / "2026-06-13" / "source_monitor_run"
    run_dir.mkdir(parents=True)
    (run_dir / "summary.json").write_text(
        json.dumps({"run_id": "source_monitor_run", "status": "passed"}, ensure_ascii=False),
        encoding="utf-8",
    )
    (run_dir / "trace.jsonl").write_text(
        "\n".join(
            [
                json.dumps({"event": "step.completed", "step_id": "official_ai_labs", "result": {"status": "pass"}}),
                json.dumps({"event": "step.completed", "step_id": "x_backfill", "result": {"status": "fail", "reason": "rate limit"}}),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (run_dir / "source-coverage.json").write_text(
        json.dumps(
            {
                "status": "pass",
                "collector": "source_coverage",
                "run_id": "source_monitor_run",
                "source_types": ["official_blog", "paper_index", "x_fallback"],
                "source_count": 3,
                "event_count": 11,
            }
        ),
        encoding="utf-8",
    )
    init_sqlite(run_dir / "run.sqlite")
    with sqlite3.connect(run_dir / "run.sqlite") as conn:
        conn.execute(
            """
            INSERT INTO sources (id, name, type, platform, status, tier, parent_person_id, collector, raw_json)
            VALUES ('src_openai', 'OpenAI Blog', 'official_blog', 'web', 'active', 0, NULL, 'official_sources', '{}')
            """
        )
        conn.execute(
            """
            INSERT INTO sources (id, name, type, platform, status, tier, parent_person_id, collector, raw_json)
            VALUES ('src_x', 'X fallback', 'x_timeline', 'x', 'probation', 1, NULL, 'x_sources', '{}')
            """
        )
        conn.execute(
            """
            INSERT INTO sources (id, name, type, platform, status, tier, parent_person_id, collector, raw_json)
            VALUES ('src_discovered_autoresearch', 'Autoresearch Methodology Lab',
                    'personal_blog', 'web', 'candidate', 2, NULL,
                    'deep_research_source_discovery', ?)
            """,
            (
                json.dumps(
                    {
                        "generated_by": "information_neurons.source_coverage_gap",
                        "source_url": "https://example-lab.org/autoresearch",
                        "host": "example-lab.org",
                        "provider": "brave",
                        "task_id": "task_source_gap_webui",
                        "task_type": "source_universe_gap_expansion",
                        "topic_id": "topic_autoresearch",
                        "normalized_event_id": "norm_autoresearch",
                        "routes": ["Research", "Agent Methodology"],
                    }
                ),
            ),
        )
        conn.execute(
            """
            INSERT INTO source_health
              (source_id, success_count, failure_count, last_status, last_run_id, updated_at)
            VALUES ('src_openai', 5, 0, 'pass', 'source_monitor_run', '2026-06-13T01:00:00Z')
            """
        )
        conn.execute(
            """
            INSERT INTO source_health
              (source_id, success_count, failure_count, last_status, last_run_id, updated_at)
            VALUES ('src_x', 1, 3, 'fail', 'source_monitor_run', '2026-06-13T01:00:00Z')
            """
        )
        conn.commit()
    monkeypatch.setenv("GETINFO_RUNTIME_PROFILE", "vps_public")
    monkeypatch.setenv("GETINFO_HOME", str(runtime))

    server = GetInfoWebServer(("127.0.0.1", 0), repo)
    thread = _start_server(server)
    try:
        payload = server._build_ui_payload({})
        dashboard = server.render_dashboard().decode("utf-8")
        port = server.server_address[1]
        status, api_payload = _read_json_url(f"http://127.0.0.1:{port}/api/source-monitor")
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()

    assert payload["sourceMonitor"]["coverage"]["source_count"] == 3
    assert payload["sourceMonitor"]["coverage"]["event_count"] == 11
    assert payload["sourceMonitor"]["sourceTypeCounts"]["official_blog"] == 1
    assert payload["sourceMonitor"]["healthCounts"]["fail"] == 1
    assert payload["sourceMonitor"]["failedSources"][0]["name"] == "X fallback"
    assert payload["sourceMonitor"]["failedSteps"][0]["stepId"] == "x_backfill"
    assert payload["sourceMonitor"]["sourceCandidates"]["counts"]["candidate"] == 1
    assert payload["sourceMonitor"]["sourceCandidates"]["items"][0]["sourceUrl"] == "https://example-lab.org/autoresearch"
    assert payload["counts"]["source_candidates"] == "1"
    assert any(item["title"] == "Autoresearch Methodology Lab" for item in payload["hero"]["actionQueue"])
    assert "Source Monitor" in dashboard
    assert "X fallback" in dashboard
    assert status == 200
    assert api_payload["healthCounts"]["fail"] == 1
    assert api_payload["coverage"]["source_count"] == 3
    assert api_payload["sourceCandidates"]["items"][0]["collector"] == "deep_research_source_discovery"


def test_webui_exposes_self_evolution_proposals(tmp_path: Path, monkeypatch) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    run_dir = runtime / "artifacts" / "runs" / "2026-06-14" / "evolution_monitor_run"
    evolution_dir = runtime / "artifacts" / "evolution" / "failed-run-repairs"
    patch_plan_dir = runtime / "artifacts" / "evolution" / "autoresearch-patch-plans"
    patch_bundle_dir = runtime / "artifacts" / "evolution" / "autoresearch-patch-bundles"
    patch_execution_dir = runtime / "artifacts" / "evolution" / "autoresearch-patch-executions"
    patch_preflight_dir = runtime / "artifacts" / "evolution" / "autoresearch-patch-preflights"
    candidate_patch_dir = runtime / "artifacts" / "evolution" / "autoresearch-candidate-patch-runs"
    candidate_eval_dir = runtime / "artifacts" / "evolution" / "autoresearch-candidate-patch-evaluations"
    candidate_exec_dir = runtime / "artifacts" / "evolution" / "autoresearch-candidate-patch-execution-results"
    run_dir.mkdir(parents=True)
    evolution_dir.mkdir(parents=True)
    patch_plan_dir.mkdir(parents=True)
    patch_bundle_dir.mkdir(parents=True)
    patch_execution_dir.mkdir(parents=True)
    patch_preflight_dir.mkdir(parents=True)
    candidate_patch_dir.mkdir(parents=True)
    candidate_eval_dir.mkdir(parents=True)
    candidate_exec_dir.mkdir(parents=True)
    (run_dir / "summary.json").write_text(
        json.dumps({"run_id": "evolution_monitor_run", "status": "passed"}, ensure_ascii=False),
        encoding="utf-8",
    )
    (run_dir / "trace.jsonl").write_text('{"event":"run.finished"}\n', encoding="utf-8")
    init_sqlite(run_dir / "run.sqlite")
    with sqlite3.connect(run_dir / "run.sqlite") as conn:
        conn.execute(
            """
            INSERT INTO skill_candidates (id, name, status, evidence_json, created_at)
            VALUES ('skill_candidate_demo', 'getinfo-demo-skill', 'candidate', '{}', 'now')
            """
        )
        conn.execute(
            """
            INSERT INTO promotion_notes (id, target_type, target_id, decision, note_md, created_at)
            VALUES ('note_repair_demo', 'failed_run_repair', 'failed_run_repair_demo',
                    'proposal', '## Failed run repair: demo\n\nNeeds repair.', 'now')
            """
        )
        conn.execute(
            """
            INSERT INTO autoresearch_patch_plans
              (id, proposal_id, task_id, run_id, domain, status, plan_uri,
               markdown_uri, plan_json, created_at, updated_at)
            VALUES ('patch_plan_demo', 'proposal_demo', 'task_demo', 'evolution_monitor_run',
                    'report', 'proposal', '/tmp/patch_plan_demo.json',
                    '/tmp/patch_plan_demo.md', '{}', 'now', 'now')
            """
        )
        conn.execute(
            """
            INSERT INTO autoresearch_patch_bundles
              (id, patch_plan_id, proposal_id, task_id, run_id, domain, status,
               bundle_uri, markdown_uri, bundle_json, created_at, updated_at)
            VALUES ('patch_bundle_demo', 'patch_plan_demo', 'proposal_demo', 'task_demo',
                    'evolution_monitor_run', 'report', 'proposal',
                    '/tmp/patch_bundle_demo.json', '/tmp/patch_bundle_demo.md',
                    '{}', 'now', 'now')
            """
        )
        conn.execute(
            """
            INSERT INTO autoresearch_patch_executions
              (id, patch_bundle_id, patch_plan_id, proposal_id, task_id, run_id, domain,
               status, execution_mode, execution_uri, markdown_uri, result_json,
               created_at, updated_at)
            VALUES ('patch_execution_demo', 'patch_bundle_demo', 'patch_plan_demo',
                    'proposal_demo', 'task_demo', 'evolution_monitor_run', 'report',
                    'ready_for_candidate_patch', 'proposal_only', '/tmp/patch_execution_demo.json',
                    '/tmp/patch_execution_demo.md', '{}', 'now', 'now')
            """
        )
        conn.execute(
            """
            INSERT INTO autoresearch_candidate_patch_runs
              (id, execution_id, patch_bundle_id, patch_plan_id, proposal_id, task_id,
               run_id, domain, status, candidate_branch, workspace_uri, artifact_uri,
               markdown_uri, result_json, created_at, updated_at)
            VALUES ('candidate_patch_run_demo', 'patch_execution_demo', 'patch_bundle_demo',
                    'patch_plan_demo', 'proposal_demo', 'task_demo', 'evolution_monitor_run',
                    'report', 'prepared_dry_run', 'autoresearch/report/demo',
                    '/tmp/workspace', '/tmp/candidate_patch_run_demo.json',
                    '/tmp/candidate_patch_run_demo.md', '{}', 'now', 'now')
            """
        )
        conn.execute(
            """
            INSERT INTO autoresearch_candidate_patch_evaluations
              (id, candidate_patch_run_id, execution_id, run_id, domain, metric_id,
               status, direction, baseline_value, before_value, after_value, delta,
               decision, evaluation_uri, markdown_uri, evaluation_json, created_at, updated_at)
            VALUES ('candidate_patch_eval_demo', 'candidate_patch_run_demo',
                    'patch_execution_demo', 'evolution_monitor_run', 'report',
                    'report_quality_pass_rate', 'awaiting_candidate_patch',
                    'higher_is_better', 0.3, 0.4, NULL, NULL,
                    'needs_after_metric', '/tmp/candidate_patch_eval_demo.json',
                    '/tmp/candidate_patch_eval_demo.md', '{}', 'now', 'now')
            """
        )
        conn.execute(
            """
            INSERT INTO autoresearch_candidate_patch_execution_results
              (id, candidate_patch_run_id, execution_id, run_id, domain, status,
               execution_mode, workspace_uri, result_uri, markdown_uri, result_json,
               created_at, updated_at)
            VALUES ('candidate_patch_exec_result_demo', 'candidate_patch_run_demo',
                    'patch_execution_demo', 'evolution_monitor_run', 'report',
                    'deferred_dry_run', 'guarded_codex_worktree', '/tmp/workspace',
                    '/tmp/candidate_patch_exec_result_demo.json',
                    '/tmp/candidate_patch_exec_result_demo.md', '{}', 'now', 'now')
            """
        )
        conn.commit()
    (evolution_dir / "failed_run_repair_demo.json").write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "status": "proposal",
                "targetType": "failed_run_repair",
                "proposalId": "failed_run_repair_demo",
                "requiresHumanApproval": True,
                "activationAllowed": False,
                "createdAt": "now",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (patch_plan_dir / "patch_plan_demo.json").write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "status": "proposal",
                "targetType": "autoresearch_patch_plan",
                "proposalId": "patch_plan_demo",
                "requiresHumanApproval": True,
                "activationAllowed": False,
                "createdAt": "now",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (patch_bundle_dir / "patch_bundle_demo.json").write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "status": "proposal",
                "targetType": "autoresearch_patch_bundle",
                "proposalId": "patch_bundle_demo",
                "requiresHumanApproval": True,
                "activationAllowed": False,
                "createdAt": "now",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (patch_execution_dir / "patch_execution_demo.json").write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "status": "ready_for_candidate_patch",
                "targetType": "autoresearch_patch_execution",
                "proposalId": "patch_execution_demo",
                "requiresHumanApproval": True,
                "activationAllowed": False,
                "createdAt": "now",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (patch_preflight_dir / "patch_execution_demo.json").write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "status": "ready_for_candidate_patch",
                "targetType": "autoresearch_patch_preflight",
                "proposalId": "patch_execution_demo",
                "requiresHumanApproval": True,
                "activationAllowed": False,
                "createdAt": "now",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (candidate_patch_dir / "candidate_patch_run_demo.json").write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "status": "prepared_dry_run",
                "targetType": "autoresearch_candidate_patch_run",
                "proposalId": "candidate_patch_run_demo",
                "requiresHumanApproval": True,
                "activationAllowed": False,
                "createdAt": "now",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (candidate_eval_dir / "candidate_patch_eval_demo.json").write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "status": "awaiting_candidate_patch",
                "targetType": "autoresearch_candidate_patch_evaluation",
                "proposalId": "candidate_patch_eval_demo",
                "requiresHumanApproval": True,
                "activationAllowed": False,
                "createdAt": "now",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (candidate_exec_dir / "candidate_patch_exec_result_demo.json").write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "status": "deferred_dry_run",
                "targetType": "autoresearch_candidate_patch_execution_result",
                "proposalId": "candidate_patch_exec_result_demo",
                "requiresHumanApproval": True,
                "activationAllowed": False,
                "createdAt": "now",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("GETINFO_RUNTIME_PROFILE", "vps_public")
    monkeypatch.setenv("GETINFO_HOME", str(runtime))

    server = GetInfoWebServer(("127.0.0.1", 0), repo)
    thread = _start_server(server)
    try:
        payload = server._build_ui_payload({})
        port = server.server_address[1]
        status, api_payload = _read_json_url(f"http://127.0.0.1:{port}/api/intelligence-monitor")
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()

    assert payload["selfEvolution"]["counts"]["failed_run_repair"] == 1
    assert payload["selfEvolution"]["counts"]["autoresearch_patch_plan:proposal"] == 1
    assert payload["selfEvolution"]["counts"]["autoresearch_patch_bundle:proposal"] == 1
    assert payload["selfEvolution"]["counts"]["autoresearch_patch_execution:ready_for_candidate_patch"] == 1
    assert payload["selfEvolution"]["counts"]["autoresearch_candidate_patch_run:prepared_dry_run"] == 1
    assert payload["selfEvolution"]["counts"]["autoresearch_candidate_patch_evaluation:awaiting_candidate_patch"] == 1
    assert payload["selfEvolution"]["counts"]["autoresearch_candidate_patch_execution_result:deferred_dry_run"] == 1
    assert payload["selfEvolution"]["skillCounts"]["candidate"] == 1
    assert payload["selfEvolution"]["artifactCounts"]["failed-run-repairs"] == 1
    assert payload["selfEvolution"]["artifactCounts"]["autoresearch-patch-plans"] == 1
    assert payload["selfEvolution"]["artifactCounts"]["autoresearch-patch-bundles"] == 1
    assert payload["selfEvolution"]["artifactCounts"]["autoresearch-patch-executions"] == 1
    assert payload["selfEvolution"]["artifactCounts"]["autoresearch-patch-preflights"] == 1
    assert payload["selfEvolution"]["artifactCounts"]["autoresearch-candidate-patch-runs"] == 1
    assert payload["selfEvolution"]["artifactCounts"]["autoresearch-candidate-patch-evaluations"] == 1
    assert payload["selfEvolution"]["artifactCounts"]["autoresearch-candidate-patch-execution-results"] == 1
    assert payload["counts"]["evolution_proposals"] == "7"
    assert payload["selfEvolution"]["items"][0]["targetType"] == "failed_run_repair"
    assert api_payload["selfEvolution"]["counts"]["failed_run_repair"] == 1
    assert api_payload["selfEvolution"]["counts"]["autoresearch_patch_plan:proposal"] == 1
    assert api_payload["selfEvolution"]["counts"]["autoresearch_patch_bundle:proposal"] == 1
    assert api_payload["selfEvolution"]["counts"]["autoresearch_patch_execution:ready_for_candidate_patch"] == 1
    assert api_payload["selfEvolution"]["counts"]["autoresearch_candidate_patch_run:prepared_dry_run"] == 1
    assert api_payload["selfEvolution"]["counts"]["autoresearch_candidate_patch_evaluation:awaiting_candidate_patch"] == 1
    assert api_payload["selfEvolution"]["counts"]["autoresearch_candidate_patch_execution_result:deferred_dry_run"] == 1


def test_webui_exposes_deployment_monitor_readiness_cost_security_and_remote_gaps(
    tmp_path: Path, monkeypatch
) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    readiness_dir = runtime / "artifacts" / "readiness"
    deployment_dir = runtime / "artifacts" / "deployment"
    notification_dir = runtime / "artifacts" / "notifications"
    security_dir = runtime / "artifacts" / "security"
    readiness_dir.mkdir(parents=True)
    deployment_dir.mkdir(parents=True)
    notification_dir.mkdir(parents=True)
    security_dir.mkdir(parents=True)
    (readiness_dir / "runtime-readiness-20260613T010000Z.json").write_text(
        json.dumps(
            {
                "status": "pass",
                "createdAt": "2026-06-13T01:00:00Z",
                "profile": "portable_pc",
                "checks": [{"id": "python", "status": "pass"}],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (deployment_dir / "post-deploy-20260613T011000Z.json").write_text(
        json.dumps(
            {
                "status": "pass",
                "createdAt": "2026-06-13T01:10:00Z",
                "profile": "portable_pc",
                "checks": [{"id": "systemd", "status": "pass"}],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (deployment_dir / "azure-cost-guard-20260613T012000Z.json").write_text(
        json.dumps(
            {
                "status": "warn",
                "createdAt": "2026-06-13T01:20:00Z",
                "monthlyEstimateUsd": 8.75,
                "budgetUsd": 10,
                "checks": [{"id": "student_credit_budget", "status": "warn"}],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (deployment_dir / "ai-provider-readiness-20260613T012500Z.json").write_text(
        json.dumps(
            {
                "status": "fail",
                "createdAt": "2026-06-13T01:25:00Z",
                "profile": "vps_public",
                "envMarkers": {"CPA_API_KEY": False, "GEMINI_API_KEY": False},
                "providerDiagnostics": {
                    "cpaChatgpt": {"configured": False},
                    "geminiApiKey": {"configured": False},
                    "vertexGemini": {
                        "gcloudAvailable": True,
                        "gcloudPath": "/usr/bin/gcloud",
                        "projectConfigured": True,
                        "locationConfigured": True,
                        "adcTokenAvailable": False,
                    },
                    "codexCli": {"available": False},
                },
                "agents": [
                    {"agent_id": "neutral_frontier_researcher_baseline", "status": "fail", "selected_provider": ""},
                    {"agent_id": "expert_lens_worker", "status": "fail", "selected_provider": ""},
                    {"agent_id": "expert_lens_cross_debate_critic", "status": "fail", "selected_provider": ""},
                ],
                "remediation": [
                    {
                        "id": "vertex_adc_login_required",
                        "required_command": "gcloud auth application-default login --no-launch-browser",
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (deployment_dir / "ai-provider-handoff-20260613T012700Z.json").write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "status": "blocked",
                "createdAt": "2026-06-13T01:27:00Z",
                "profile": "vps_public",
                "repo": "/opt/getinformation/repo",
                "envFile": "/opt/getinformation/secrets/env/getinformation.env",
                "readinessStatus": "fail",
                "recommendedPath": {
                    "provider": "vertex_gemini",
                    "reason": "GCloud, project, and location are already configured; only ADC login is missing.",
                },
                "blockers": [
                    "No high-reasoning provider is currently selectable for dynamic research agents.",
                    "Vertex Gemini is closest to ready, but application-default credentials are missing.",
                ],
                "providerPaths": [
                    {
                        "id": "vertex_gemini",
                        "status": "needs_adc_login",
                        "setupCommands": ["ssh info 'gcloud auth application-default login --no-launch-browser'"],
                        "verificationCommand": "ssh info 'gcloud auth application-default print-access-token >/dev/null'",
                        "activationCommand": "ssh info 'cd /opt/getinformation/repo && sudo GETINFO_HOME=/opt/getinformation .venv/bin/python scripts/activate_ai_provider_after_auth.py --profile vps_public --execute'",
                    }
                ],
                "postAuthRecovery": {
                    "watcherCommand": "ssh info 'cd /opt/getinformation/repo && sudo GETINFO_HOME=/opt/getinformation .venv/bin/python scripts/ai_provider_activation_watcher.py --repo-root /opt/getinformation/repo --profile vps_public --execute --force'",
                    "directActivationCommand": "ssh info 'cd /opt/getinformation/repo && sudo GETINFO_HOME=/opt/getinformation .venv/bin/python scripts/activate_ai_provider_after_auth.py --profile vps_public --execute'",
                    "automaticWhenSystemdTimerActive": True,
                    "chain": [
                        "ai_provider_readiness",
                        "daily_heavy_dynamic_contract",
                        "expert_lens_acceptance",
                        "goal_loop_status",
                    ],
                    "expectedArtifacts": [
                        "artifacts/deployment/ai-provider-readiness-*.json",
                        "artifacts/deployment/ai-provider-activation-*.json",
                        "artifacts/runs/*/*/expert-lens-debate.json",
                        "artifacts/deployment/expert-lens-acceptance-*.json",
                    ],
                    "successCriteria": [
                        "ai-provider-readiness status is pass for vps_public",
                        "expert-lens acceptance status is pass",
                    ],
                },
                "jsonPath": "/opt/getinformation/artifacts/deployment/ai-provider-handoff-test.json",
                "markdownPath": "/opt/getinformation/artifacts/deployment/ai-provider-handoff-test.md",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (deployment_dir / "ai-provider-activation-20260613T012800Z.json").write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "status": "fail",
                "createdAt": "2026-06-13T01:28:00Z",
                "profile": "vps_public",
                "repo": "/opt/getinformation/repo",
                "home": "/opt/getinformation",
                "envFile": "/opt/getinformation/secrets/env/getinformation.env",
                "execute": True,
                "skipDailyHeavy": False,
                "skipExpertLens": False,
                "steps": [
                    {
                        "id": "ai_provider_readiness",
                        "title": "Verify at least one high-reasoning AI provider is available",
                        "status": "pass",
                        "required": True,
                    },
                    {
                        "id": "daily_heavy_dynamic_contract",
                        "title": "Run the dynamic daily-heavy contract to exercise research agents",
                        "status": "fail",
                        "required": True,
                        "stderrTail": "contract failed during expert lens stage",
                    },
                    {
                        "id": "expert_lens_acceptance",
                        "title": "Validate Expert Lens RAG + Debate live artifact quality",
                        "status": "skipped",
                        "required": True,
                        "reason": "skipped_prior_required_failed",
                    },
                    {
                        "id": "goal_loop_status",
                        "title": "Refresh the private research OS goal-loop scoreboard",
                        "status": "pass",
                        "required": False,
                    },
                ],
                "handoffRefresh": {
                    "status": "pass",
                    "handoffStatus": "blocked",
                    "recommendedProvider": "vertex_gemini",
                    "recommendedReason": "ADC is still missing.",
                    "jsonPath": "/opt/getinformation/artifacts/deployment/ai-provider-handoff-after-activation.json",
                    "markdownPath": "/opt/getinformation/artifacts/deployment/ai-provider-handoff-after-activation.md",
                    "blockerCount": 1,
                },
                "nextManualAction": "Complete the recommended provider handoff action, then rerun this command with --execute.",
                "artifactPath": "/opt/getinformation/artifacts/deployment/ai-provider-activation-test.json",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (deployment_dir / "ai-provider-activation-watcher-20260613T012900Z.json").write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "status": "blocked",
                "createdAt": "2026-06-13T01:29:00Z",
                "profile": "vps_public",
                "execute": True,
                "force": False,
                "action": "handoff_blocked",
                "readinessStatus": "fail",
                "readinessArtifactPath": "/opt/getinformation/artifacts/deployment/ai-provider-readiness-test.json",
                "latestActivationPath": "/opt/getinformation/artifacts/deployment/ai-provider-activation-test.json",
                "alreadyActivated": False,
                "activationStatus": "",
                "activationArtifactPath": "",
                "handoffStatus": "blocked",
                "handoffJsonPath": "/opt/getinformation/artifacts/deployment/ai-provider-handoff-test.json",
                "handoffMarkdownPath": "/opt/getinformation/artifacts/deployment/ai-provider-handoff-test.md",
                "blockerTaskStatus": "blocked_task_persisted",
                "blockerTaskArtifactPath": "/opt/getinformation/artifacts/deployment/ai-provider-blocker-task-test.json",
                "blockerTaskId": "ai_provider_readiness_task_test",
                "nextAction": "Complete the recommended AI-provider handoff.",
                "artifactPath": "/opt/getinformation/artifacts/deployment/ai-provider-activation-watcher-test.json",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (deployment_dir / "ai-provider-blocker-task-20260613T012905Z.json").write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "status": "blocked_task_persisted",
                "createdAt": "2026-06-13T01:29:05Z",
                "profile": "vps_public",
                "runtimeStateDb": str(runtime / "data" / "runtime.sqlite"),
                "taskInserted": True,
                "recommendedProvider": "vertex_gemini",
                "task": {
                    "id": "ai_provider_readiness_task_test",
                    "taskType": "ai_provider_readiness_repair",
                    "status": "blocked",
                    "priority": "p0",
                    "query": "Resolve AI provider readiness for dynamic research agents via vertex_gemini",
                },
                "artifactPath": "/opt/getinformation/artifacts/deployment/ai-provider-blocker-task-test.json",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (notification_dir / "provider-blocker-20260613T013100Z.json").write_text(
        json.dumps(
            {
                "status": "blocked",
                "profile": "vps_public",
                "timestamp": "20260613T013100Z",
                "blocker": {
                    "blocked": True,
                    "watcherStatus": "blocked",
                    "watcherAction": "handoff_blocked",
                    "handoffStatus": "blocked",
                    "readinessStatus": "fail",
                    "recommendedProvider": "vertex_gemini",
                    "recommendedProviderStatus": "needs_adc_login",
                    "blockers": ["Vertex application-default credentials are missing."],
                    "setupCommands": ["ssh info 'gcloud auth application-default login --no-launch-browser'"],
                    "verificationCommand": "ssh info 'gcloud auth application-default print-access-token >/dev/null'",
                    "activationCommand": "ssh info 'cd /opt/getinformation/repo && sudo GETINFO_HOME=/opt/getinformation .venv/bin/python scripts/activate_ai_provider_after_auth.py --profile vps_public --execute'",
                    "nextAction": "Complete the recommended AI-provider handoff.",
                },
                "notification": {"status": "sent", "channel": "webui_inbox"},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (deployment_dir / "expert-lens-backlog-bridge-20260613T012600Z.json").write_text(
        json.dumps(
            {
                "status": "pass",
                "createdAt": "2026-06-13T01:26:00Z",
                "profile": "vps_public",
                "runtimeStateDb": str(runtime / "data" / "runtime.sqlite"),
                "debatePath": "/opt/getinformation/artifacts/runs/2026-06-13/run/expert-lens-debate.json",
                "evaluationPath": "/opt/getinformation/artifacts/runs/2026-06-13/run/expert-lens-depth-loop/iter.json",
                "insertedTaskCount": 3,
                "candidateTaskCount": 2,
                "manualBlockedTaskCount": 1,
                "checks": {
                    "debate_artifact_found": True,
                    "evaluation_artifact_found": True,
                    "runtime_tasks_persisted": True,
                },
                "summary": {
                    "statusCounts": {"candidate": 2, "blocked": 1},
                    "taskTypeCounts": {"expert_corpus_backfill": 1, "source_document_backfill": 1},
                    "sampleTasks": [{"id": "task_bridge", "status": "candidate"}],
                },
                "artifactPath": "/opt/getinformation/artifacts/deployment/expert-lens-backlog-bridge-test.json",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (deployment_dir / "expert-lens-backlog-executor-20260613T012650Z.json").write_text(
        json.dumps(
            {
                "status": "pass",
                "createdAt": "2026-06-13T01:26:50Z",
                "profile": "vps_public",
                "runtimeStateDb": str(runtime / "data" / "runtime.sqlite"),
                "runArtifactPath": "/opt/getinformation/artifacts/runs/2026-06-13/run/expert-lens-backlog-executor.json",
                "schedule": {"queued_count": 4, "deferred_count": 1},
                "execution": {
                    "completed": 4,
                    "blocked": 0,
                    "inserted_event_count": 17,
                    "round_count": 8,
                },
                "grounding": {"document_count": 6, "chunk_count": 9},
                "after": {
                    "expertCorpusDocumentCount": 38,
                    "expertIdeaSignatureCount": 41,
                    "sourceDocumentCount": 7600,
                    "documentChunkCount": 7710,
                },
                "pendingBridgeTaskCount": 4,
                "idleNoPendingTasks": False,
                "checks": {
                    "bridge_tasks_found": True,
                    "tasks_scheduled": True,
                    "tasks_executed_or_already_done": True,
                    "expert_corpus_available": True,
                },
                "artifactPath": "/opt/getinformation/artifacts/deployment/expert-lens-backlog-executor-test.json",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (security_dir / "secrets-inventory-20260613T013000Z.json").write_text(
        json.dumps(
            {
                "status": "pass",
                "createdAt": "2026-06-13T01:30:00Z",
                "items": [
                    {"key": "CPA_API_KEY", "present": True, "source": "env_file"},
                    {"key": "BRAVE_SEARCH_API_KEY", "present": False, "source": ""},
                    {"key": "FEISHU_WEBHOOK_URL", "present": True, "source": "environment"},
                ],
                "checks": [{"id": "repo_secret_scan", "status": "pass"}],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("GETINFO_RUNTIME_PROFILE", "vps_public")
    monkeypatch.setenv("GETINFO_HOME", str(runtime))

    server = GetInfoWebServer(("127.0.0.1", 0), repo)
    thread = _start_server(server)
    try:
        payload = server._build_ui_payload({})
        dashboard = server.render_dashboard().decode("utf-8")
        port = server.server_address[1]
        status, api_payload = _read_json_url(f"http://127.0.0.1:{port}/api/deployment-monitor")
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()

    assert payload["deploymentMonitor"]["status"] == "fail"
    assert payload["deploymentMonitor"]["readiness"]["status"] == "pass"
    assert payload["deploymentMonitor"]["postDeploy"]["status"] == "pass"
    assert payload["deploymentMonitor"]["costGuard"]["status"] == "warn"
    assert payload["deploymentMonitor"]["costGuard"]["monthlyEstimateUsd"] == 8.75
    assert payload["deploymentMonitor"]["aiProviderReadiness"]["status"] == "fail"
    assert payload["deploymentMonitor"]["aiProviderReadiness"]["agentCount"] == 3
    assert payload["deploymentMonitor"]["aiProviderReadiness"]["readyAgentCount"] == 0
    assert payload["deploymentMonitor"]["aiProviderReadiness"]["remediationCommandCount"] == 1
    assert payload["deploymentMonitor"]["aiProviderReadiness"]["remediationIds"] == ["vertex_adc_login_required"]
    assert payload["deploymentMonitor"]["aiProviderReadiness"]["remediationCommands"] == [
        "gcloud auth application-default login --no-launch-browser"
    ]
    assert payload["deploymentMonitor"]["aiProviderReadiness"]["vertexGcloudAvailable"] is True
    assert payload["deploymentMonitor"]["aiProviderReadiness"]["vertexAdcTokenAvailable"] is False
    assert payload["deploymentMonitor"]["aiProviderReadiness"]["vertexProjectConfigured"] is True
    assert payload["deploymentMonitor"]["aiProviderReadiness"]["geminiApiKeyConfigured"] is False
    assert payload["deploymentMonitor"]["aiProviderReadiness"]["codexCliAvailable"] is False
    assert payload["deploymentMonitor"]["aiProviderHandoff"]["status"] == "blocked"
    assert payload["deploymentMonitor"]["aiProviderHandoff"]["recommendedProvider"] == "vertex_gemini"
    assert payload["deploymentMonitor"]["aiProviderHandoff"]["recommendedProviderStatus"] == "needs_adc_login"
    assert payload["deploymentMonitor"]["aiProviderHandoff"]["setupCommandCount"] == 1
    assert payload["deploymentMonitor"]["aiProviderHandoff"]["recommendedSetupCommands"] == [
        "ssh info 'gcloud auth application-default login --no-launch-browser'"
    ]
    assert payload["deploymentMonitor"]["aiProviderHandoff"]["recommendedVerificationCommands"] == [
        "ssh info 'gcloud auth application-default print-access-token >/dev/null'"
    ]
    assert payload["deploymentMonitor"]["aiProviderHandoff"]["postAuthRecoveryAutomatic"] is True
    assert payload["deploymentMonitor"]["aiProviderHandoff"]["postAuthRecoveryChain"] == [
        "ai_provider_readiness",
        "daily_heavy_dynamic_contract",
        "expert_lens_acceptance",
        "goal_loop_status",
    ]
    assert payload["deploymentMonitor"]["aiProviderHandoff"]["postAuthRecoveryExpectedArtifactCount"] == 4
    assert "ai_provider_activation_watcher.py" in payload["deploymentMonitor"]["aiProviderHandoff"]["postAuthRecoveryWatcherCommand"]
    assert payload["deploymentMonitor"]["aiProviderHandoff"]["blockerCount"] == 2
    assert "application-default credentials are missing" in payload["deploymentMonitor"]["aiProviderHandoff"]["blockers"][1]
    assert payload["deploymentMonitor"]["aiProviderActivation"]["status"] == "fail"
    assert payload["deploymentMonitor"]["aiProviderActivation"]["execute"] is True
    assert payload["deploymentMonitor"]["aiProviderActivation"]["stepCount"] == 4
    assert payload["deploymentMonitor"]["aiProviderActivation"]["failedStepCount"] == 2
    assert payload["deploymentMonitor"]["aiProviderActivation"]["stepStatuses"] == {
        "ai_provider_readiness": "pass",
        "daily_heavy_dynamic_contract": "fail",
        "expert_lens_acceptance": "skipped",
        "goal_loop_status": "pass",
    }
    assert payload["deploymentMonitor"]["aiProviderActivation"]["handoffRefreshHandoffStatus"] == "blocked"
    assert payload["deploymentMonitor"]["aiProviderActivation"]["handoffRefreshRecommendedProvider"] == "vertex_gemini"
    assert payload["deploymentMonitor"]["aiProviderActivationWatcher"]["status"] == "blocked"
    assert payload["deploymentMonitor"]["aiProviderActivationWatcher"]["action"] == "handoff_blocked"
    assert payload["deploymentMonitor"]["aiProviderActivationWatcher"]["readinessStatus"] == "fail"
    assert payload["deploymentMonitor"]["aiProviderActivationWatcher"]["handoffStatus"] == "blocked"
    assert payload["deploymentMonitor"]["aiProviderActivationWatcher"]["blockerTaskStatus"] == "blocked_task_persisted"
    assert payload["deploymentMonitor"]["aiProviderActivationWatcher"]["blockerTaskId"] == "ai_provider_readiness_task_test"
    assert payload["deploymentMonitor"]["aiProviderBlockerTask"]["status"] == "blocked_task_persisted"
    assert payload["deploymentMonitor"]["aiProviderBlockerTask"]["taskInserted"] is True
    assert payload["deploymentMonitor"]["aiProviderBlockerTask"]["taskId"] == "ai_provider_readiness_task_test"
    assert payload["deploymentMonitor"]["aiProviderBlockerTask"]["taskStatus"] == "blocked"
    assert payload["deploymentMonitor"]["aiProviderBlockerTask"]["taskType"] == "ai_provider_readiness_repair"
    assert payload["deploymentMonitor"]["aiProviderBlockerTask"]["recommendedProvider"] == "vertex_gemini"
    assert payload["deploymentMonitor"]["providerBlockerNotification"]["status"] == "blocked"
    assert payload["deploymentMonitor"]["providerBlockerNotification"]["notificationStatus"] == "sent"
    assert payload["deploymentMonitor"]["providerBlockerNotification"]["recommendedProvider"] == "vertex_gemini"
    assert payload["deploymentMonitor"]["providerBlockerNotification"]["recommendedProviderStatus"] == "needs_adc_login"
    assert payload["deploymentMonitor"]["expertLensBacklogBridge"]["status"] == "pass"
    assert payload["deploymentMonitor"]["expertLensBacklogBridge"]["insertedTaskCount"] == 3
    assert payload["deploymentMonitor"]["expertLensBacklogBridge"]["candidateTaskCount"] == 2
    assert payload["deploymentMonitor"]["expertLensBacklogBridge"]["manualBlockedTaskCount"] == 1
    assert payload["deploymentMonitor"]["expertLensBacklogExecutor"]["status"] == "pass"
    assert payload["deploymentMonitor"]["expertLensBacklogExecutor"]["queuedCount"] == 4
    assert payload["deploymentMonitor"]["expertLensBacklogExecutor"]["completedCount"] == 4
    assert payload["deploymentMonitor"]["expertLensBacklogExecutor"]["insertedEventCount"] == 17
    assert payload["deploymentMonitor"]["expertLensBacklogExecutor"]["pendingBridgeTaskCount"] == 4
    assert payload["deploymentMonitor"]["expertLensBacklogExecutor"]["idleNoPendingTasks"] is False
    assert payload["deploymentMonitor"]["expertLensBacklogExecutor"]["expertCorpusDocumentCount"] == 38
    assert payload["deploymentMonitor"]["secretsInventory"]["status"] == "pass"
    assert payload["deploymentMonitor"]["secretsInventory"]["presentSecretCount"] == 2
    assert payload["deploymentMonitor"]["secretsInventory"]["missingSecretCount"] == 1
    assert payload["deploymentMonitor"]["secretsInventory"]["leakedSecretCount"] == 0
    assert payload["deploymentMonitor"]["vpsAcceptance"]["status"] == "missing"
    assert payload["deploymentMonitor"]["webuiRemoteAcceptance"]["status"] == "missing"
    assert "Deployment Monitor" in dashboard
    assert "Remote WebUI Acceptance" in dashboard
    assert "AI Provider Readiness" in dashboard
    assert "AI Provider Handoff" in dashboard
    assert "Goal Autopilot" in dashboard
    assert "AI Provider Activation" in dashboard
    assert "Provider Blocker Push" in dashboard
    assert "Provider Blocker Task" in dashboard
    assert "daily_heavy_dynamic_contract:fail" in dashboard
    assert "ai_provider_readiness_task_test" in dashboard
    assert "ai_provider_readiness_repair" in dashboard
    assert "handoff blocked via vertex_gemini" in dashboard
    assert "vertex_gemini" in dashboard
    assert "needs_adc_login" in dashboard
    assert "ssh info &#x27;gcloud auth application-default login --no-launch-browser&#x27;" in dashboard
    assert "vertex gcloud true / adc false" in dashboard
    assert "vertex_adc_login_required" in dashboard
    assert "gcloud auth application-default login --no-launch-browser" in dashboard
    assert "azure-cost-guard" in dashboard
    assert status == 200
    assert api_payload["readiness"]["profile"] == "portable_pc"
    assert api_payload["aiProviderReadiness"]["status"] == "fail"
    assert api_payload["aiProviderHandoff"]["recommendedProvider"] == "vertex_gemini"
    assert api_payload["aiProviderHandoff"]["setupCommands"] == [
        "ssh info 'gcloud auth application-default login --no-launch-browser'"
    ]
    assert api_payload["aiProviderHandoff"]["recommendedActivationCommands"] == [
        "ssh info 'cd /opt/getinformation/repo && sudo GETINFO_HOME=/opt/getinformation .venv/bin/python scripts/activate_ai_provider_after_auth.py --profile vps_public --execute'"
    ]
    assert api_payload["aiProviderHandoff"]["postAuthRecoveryChain"][2] == "expert_lens_acceptance"
    assert api_payload["aiProviderHandoff"]["postAuthRecoverySuccessCriteria"] == [
        "ai-provider-readiness status is pass for vps_public",
        "expert-lens acceptance status is pass",
    ]
    assert api_payload["aiProviderActivation"]["failedSteps"][0]["id"] == "daily_heavy_dynamic_contract"
    assert "contract failed" in api_payload["aiProviderActivation"]["failedSteps"][0]["reason"]
    assert api_payload["aiProviderActivationWatcher"]["action"] == "handoff_blocked"
    assert api_payload["aiProviderActivationWatcher"]["blockerTaskId"] == "ai_provider_readiness_task_test"
    assert api_payload["aiProviderBlockerTask"]["taskStatus"] == "blocked"
    assert api_payload["aiProviderBlockerTask"]["taskQuery"] == "Resolve AI provider readiness for dynamic research agents via vertex_gemini"
    assert api_payload["providerBlockerNotification"]["notificationStatus"] == "sent"
    assert api_payload["expertLensBacklogBridge"]["statusCounts"]["candidate"] == 2
    assert api_payload["expertLensBacklogExecutor"]["documentChunkCount"] == 7710
    assert api_payload["vpsAcceptance"]["requiredProfile"] == "vps_public"


def test_goal_autopilot_summary_compacts_latest_gate_and_command_results(tmp_path: Path) -> None:
    path = tmp_path / "goal-autopilot.json"
    path.write_text(
        json.dumps(
            {
                "status": "executed_fail",
                "createdAt": "2026-06-17T13:36:34Z",
                "goalStatus": "in_progress",
                "goalSummary": {"complete_dimension_count": 8, "dimension_count": 10},
                "postGoalStatus": "in_progress",
                "postGoalSummary": {"complete_dimension_count": 8, "dimension_count": 10},
                "postBlockingGate": {
                    "dimensionId": "deployment_ops_migration",
                    "id": "ai_provider_readiness_passed",
                    "latestPath": "/opt/getinformation/artifacts/deployment/ai-provider-readiness-new.json",
                },
                "executeRequested": True,
                "decision": {
                    "status": "executable",
                    "reason": "All command segments are allowlisted repo-local Python validation scripts.",
                    "canExecute": True,
                    "command": "python3 scripts/ai_provider_readiness.py --profile vps_public",
                    "gate": {
                        "dimensionId": "deployment_ops_migration",
                        "id": "ai_provider_readiness_passed",
                        "status": "no_single_match",
                        "latestPath": "/opt/getinformation/artifacts/deployment/ai-provider-readiness-latest.json",
                    },
                },
                "commandResults": [
                    {"argv": ["python3", "scripts/ai_provider_readiness.py"], "returncode": 1},
                    {"argv": ["python3", "scripts/goal_loop_status.py"], "returncode": 0},
                ],
                "followupActions": [
                    {
                        "id": "vertex_adc_login_required",
                        "title": "Authorize Vertex Gemini application-default credentials",
                        "command": "ssh info 'gcloud auth application-default login --no-launch-browser'",
                        "requiresManual": True,
                    }
                ],
                "providerHandoff": {
                    "status": "pass",
                    "handoffStatus": "blocked",
                    "readinessStatus": "fail",
                    "recommendedProvider": "vertex_gemini",
                    "recommendedReason": "ADC login is closest.",
                    "blockerCount": 2,
                    "jsonPath": "/opt/getinformation/artifacts/deployment/ai-provider-handoff.json",
                    "markdownPath": "/opt/getinformation/artifacts/deployment/ai-provider-handoff.md",
                },
                "nextAction": "Complete provider/operator handoff: Authorize Vertex Gemini application-default credentials.",
                "markdownPath": "/opt/getinformation/repo/artifacts/goals/latest/goal-autopilot.md",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    summary = _summarize_goal_autopilot(path)

    assert summary["status"] == "executed_fail"
    assert summary["goalStatus"] == "in_progress"
    assert summary["postGoalStatus"] == "in_progress"
    assert summary["gateId"] == "ai_provider_readiness_passed"
    assert summary["postGateId"] == "ai_provider_readiness_passed"
    assert summary["dimensionId"] == "deployment_ops_migration"
    assert summary["postLatestEvidencePath"].endswith("ai-provider-readiness-new.json")
    assert summary["canExecute"] is True
    assert summary["commandResultCount"] == 2
    assert summary["failedCommandResultCount"] == 1
    assert summary["followupActionCount"] == 1
    assert summary["manualActionCount"] == 1
    assert summary["firstFollowupTitle"] == "Authorize Vertex Gemini application-default credentials"
    assert summary["providerHandoff"]["status"] == "pass"
    assert summary["providerHandoff"]["handoffStatus"] == "blocked"
    assert summary["providerHandoff"]["recommendedProvider"] == "vertex_gemini"
    assert summary["providerHandoff"]["markdownPath"].endswith("ai-provider-handoff.md")
    assert "provider/operator handoff" in summary["nextAction"]
    assert summary["latestEvidencePath"].endswith("ai-provider-readiness-latest.json")


def test_deployment_monitor_surfaces_remote_runner_proof_details(tmp_path: Path, monkeypatch) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    deployment_dir = runtime / "artifacts" / "deployment"
    deployment_dir.mkdir(parents=True)
    (deployment_dir / "remote-vps-acceptance-20260613T020000Z.json").write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "status": "pass",
                "createdAt": "2026-06-13T02:00:00Z",
                "host": "azureuser@example.test",
                "remoteProfile": "vps_public",
                "webuiUrl": "http://127.0.0.1:8765",
                "preflight": {"status": "pass", "returncode": 0},
                "remote": {"status": "pass", "returncode": 0},
                "fetch": {
                    "status": "pass",
                    "remoteArtifactSources": [
                        "/opt/getinformation/artifacts/deployment/vps-acceptance-20260613T020000Z.json",
                        "/opt/getinformation/artifacts/deployment/webui-remote-acceptance-20260613T020000Z.json",
                    ],
                },
                "import": {"status": "pass", "importedCount": 2},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("GETINFO_RUNTIME_PROFILE", "local_dev")
    monkeypatch.setenv("GETINFO_HOME", str(runtime))

    server = GetInfoWebServer(("127.0.0.1", 0), repo)
    thread = _start_server(server)
    try:
        dashboard = server.render_dashboard().decode("utf-8")
        port = server.server_address[1]
        status, api_payload = _read_json_url(f"http://127.0.0.1:{port}/api/deployment-monitor")
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()

    assert status == 200
    remote_runner = api_payload["remoteRunner"]
    assert remote_runner["status"] == "pass"
    assert remote_runner["host"] == "azureuser@example.test"
    assert remote_runner["remoteProfile"] == "vps_public"
    assert remote_runner["preflightStatus"] == "pass"
    assert remote_runner["remoteStatus"] == "pass"
    assert remote_runner["importedAcceptanceCount"] == 2
    assert remote_runner["remoteArtifactSourceCount"] == 2
    assert "Remote Acceptance Runner" in dashboard
    assert "preflight pass" in dashboard
    assert "remote pass" in dashboard
    assert "imported 2" in dashboard
    assert "sources 2" in dashboard


def test_deployment_monitor_surfaces_remote_vps_live_probe_failure(tmp_path: Path, monkeypatch) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    deployment_dir = runtime / "artifacts" / "deployment"
    deployment_dir.mkdir(parents=True)
    (deployment_dir / "remote-vps-probe-20260615T000000Z.json").write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "status": "fail",
                "createdAt": "2026-06-15T00:00:00Z",
                "host": "info",
                "profile": "local_dev",
                "returncode": 255,
                "timeoutSeconds": 8,
                "stdoutTail": "",
                "stderrTail": "ssh: connect to host 20.205.235.189 port 22: Operation timed out\n",
                "validation": {"status": "pass", "blockers": []},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("GETINFO_RUNTIME_PROFILE", "local_dev")
    monkeypatch.setenv("GETINFO_HOME", str(runtime))

    server = GetInfoWebServer(("127.0.0.1", 0), repo)
    thread = _start_server(server)
    try:
        dashboard = server.render_dashboard().decode("utf-8")
        port = server.server_address[1]
        status, api_payload = _read_json_url(f"http://127.0.0.1:{port}/api/deployment-monitor")
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()

    assert status == 200
    assert api_payload["status"] == "fail"
    assert api_payload["remoteVpsProbe"]["status"] == "fail"
    assert api_payload["remoteVpsProbe"]["returncode"] == 255
    assert "Operation timed out" in api_payload["remoteVpsProbe"]["stderrTail"]
    assert "Remote VPS Probe" in dashboard
    assert "returncode 255" in dashboard
    assert "Operation timed out" in dashboard


def test_deployment_monitor_surfaces_azure_ssh_diagnostics(tmp_path: Path, monkeypatch) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    deployment_dir = runtime / "artifacts" / "deployment"
    deployment_dir.mkdir(parents=True)
    (deployment_dir / "azure-ssh-diagnostics-20260615T010000Z.json").write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "status": "fail",
                "createdAt": "2026-06-15T01:00:00Z",
                "profile": "local_dev",
                "resourceGroup": "rg-getinformation-prod",
                "vmName": "vm-getinformation-prod",
                "expectedPublicIp": "20.205.235.189",
                "sourceCidr": "198.51.100.10/32",
                "publicIps": ["203.0.113.88"],
                "powerState": "VM running",
                "sshRuleSummary": {"matchCount": 0, "matches": [], "sourceCidr": "198.51.100.10/32"},
                "checks": [
                    {"id": "azure_public_ip_matches_ssh_alias", "status": "fail"},
                    {"id": "azure_nsg_ssh_rule", "status": "fail"},
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("GETINFO_RUNTIME_PROFILE", "local_dev")
    monkeypatch.setenv("GETINFO_HOME", str(runtime))

    server = GetInfoWebServer(("127.0.0.1", 0), repo)
    thread = _start_server(server)
    try:
        dashboard = server.render_dashboard().decode("utf-8")
        port = server.server_address[1]
        status, api_payload = _read_json_url(f"http://127.0.0.1:{port}/api/deployment-monitor")
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()

    assert status == 200
    assert api_payload["azureSshDiagnostics"]["status"] == "fail"
    assert api_payload["azureSshDiagnostics"]["powerState"] == "VM running"
    assert api_payload["azureSshDiagnostics"]["publicIps"] == ["203.0.113.88"]
    assert api_payload["azureSshDiagnostics"]["sshRuleSummary"]["matchCount"] == 0
    assert "Azure SSH Diagnostics" in dashboard
    assert "power VM running" in dashboard
    assert "ips 203.0.113.88" in dashboard
    assert "ssh rules 0" in dashboard


def test_deployment_monitor_surfaces_deployment_proof_verification_receipt(tmp_path: Path, monkeypatch) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    deployment_dir = runtime / "artifacts" / "deployment"
    deployment_dir.mkdir(parents=True)
    (deployment_dir / "deployment-proof-verification-20260613T123000Z.json").write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "status": "fail",
                "createdAt": "2026-06-13T12:30:00Z",
                "completeProof": False,
                "contracts": {
                    "remoteRunner": {"status": "missing", "reasons": ["missing_artifact"]},
                    "vpsAcceptance": {"status": "pass", "artifactName": "vps-acceptance-20260613T120000Z.json"},
                    "webuiRemoteAcceptance": {"status": "pass", "artifactName": "webui-remote-acceptance-20260613T120000Z.json"},
                    "sourceCoverageEvidence": {
                        "status": "pass",
                        "artifactName": "source-coverage.json",
                        "sourceCount": 18,
                        "sourceTypeCount": 9,
                        "eventCount": 21,
                        "eventSourceCount": 18,
                    },
                    "sourceLinkage": {"status": "fail", "reasons": ["remote_sources_missing"]},
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("GETINFO_RUNTIME_PROFILE", "local_dev")
    monkeypatch.setenv("GETINFO_HOME", str(runtime))

    server = GetInfoWebServer(("127.0.0.1", 0), repo)
    thread = _start_server(server)
    try:
        dashboard = server.render_dashboard().decode("utf-8")
        port = server.server_address[1]
        status, api_payload = _read_json_url(f"http://127.0.0.1:{port}/api/deployment-monitor")
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()

    assert status == 200
    proof = api_payload["deploymentProofVerification"]
    assert proof["status"] == "fail"
    assert proof["completeProof"] is False
    assert proof["contractStatuses"] == {
        "remoteRunner": "missing",
        "vpsAcceptance": "pass",
        "webuiRemoteAcceptance": "pass",
        "sourceCoverageEvidence": "pass",
        "sourceLinkage": "fail",
    }
    assert proof["sourceCoverageEvidence"] == {
        "status": "pass",
        "artifactName": "source-coverage.json",
        "sourceCount": 18,
        "sourceTypeCount": 9,
        "eventCount": 21,
        "eventSourceCount": 18,
    }
    assert "Deployment Proof Verification" in dashboard
    assert "remoteRunner missing" in dashboard
    assert "sourceCoverageEvidence pass" in dashboard
    assert "events 21" in dashboard
    assert "sourceLinkage fail" in dashboard


def test_deployment_monitor_keeps_remote_runner_production_proof_when_latest_is_validation(tmp_path: Path, monkeypatch) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    deployment_dir = runtime / "artifacts" / "deployment"
    deployment_dir.mkdir(parents=True)
    (deployment_dir / "remote-vps-acceptance-20260613T021000Z.json").write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "status": "pass",
                "createdAt": "2026-06-13T02:10:00Z",
                "host": "azureuser@example.test",
                "remoteProfile": "vps_public",
                "preflight": {"status": "pass"},
                "remote": {"status": "pass"},
                "fetch": {
                    "remoteArtifactSources": [
                        "/opt/getinformation/artifacts/deployment/vps-acceptance-20260613T021000Z.json",
                        "/opt/getinformation/artifacts/deployment/webui-remote-acceptance-20260613T021000Z.json",
                    ]
                },
                "import": {"status": "pass", "importedCount": 2},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (deployment_dir / "remote-vps-acceptance-20260613T021500Z.json").write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "status": "validation_pass",
                "mode": "validate_only",
                "createdAt": "2026-06-13T02:15:00Z",
                "host": "azureuser@example.test",
                "remoteProfile": "vps_public",
                "validation": {"status": "pass", "blockers": []},
                "preflight": None,
                "remote": None,
                "fetch": None,
                "import": None,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("GETINFO_RUNTIME_PROFILE", "local_dev")
    monkeypatch.setenv("GETINFO_HOME", str(runtime))

    server = GetInfoWebServer(("127.0.0.1", 0), repo)
    thread = _start_server(server)
    try:
        dashboard = server.render_dashboard().decode("utf-8")
        port = server.server_address[1]
        status, api_payload = _read_json_url(f"http://127.0.0.1:{port}/api/deployment-monitor")
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()

    assert status == 200
    assert api_payload["remoteRunner"]["status"] == "validation_pass"
    proof = api_payload["remoteRunnerProductionProof"]
    assert proof["status"] == "pass"
    assert proof["preflightStatus"] == "pass"
    assert proof["remoteStatus"] == "pass"
    assert proof["importedAcceptanceCount"] == 2
    assert proof["remoteArtifactSourceCount"] == 2
    assert "Remote Runner Production Proof" in dashboard


def test_deployment_monitor_surfaces_remote_deploy_receipt(tmp_path: Path, monkeypatch) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    deployment_dir = runtime / "artifacts" / "deployment"
    deployment_dir.mkdir(parents=True)
    (deployment_dir / "remote-vps-deploy-20260613T030000Z.json").write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "status": "pass",
                "createdAt": "2026-06-13T03:00:00Z",
                "host": "azureuser@example.test",
                "remoteProfile": "vps_public",
                "webuiUrl": "http://127.0.0.1:8765",
                "bundlePath": "/tmp/getinformation-runtime.tar.gz",
                "bootstrap": {"status": "pass"},
                "acceptance": {
                    "status": "pass",
                    "preflight": {"status": "pass"},
                    "remote": {"status": "pass"},
                    "import": {"status": "pass", "importedCount": 2},
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("GETINFO_RUNTIME_PROFILE", "local_dev")
    monkeypatch.setenv("GETINFO_HOME", str(runtime))

    server = GetInfoWebServer(("127.0.0.1", 0), repo)
    thread = _start_server(server)
    try:
        dashboard = server.render_dashboard().decode("utf-8")
        port = server.server_address[1]
        status, api_payload = _read_json_url(f"http://127.0.0.1:{port}/api/deployment-monitor")
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()

    assert status == 200
    remote_deploy = api_payload["remoteDeploy"]
    assert remote_deploy["status"] == "pass"
    assert remote_deploy["host"] == "azureuser@example.test"
    assert remote_deploy["bootstrapStatus"] == "pass"
    assert remote_deploy["acceptanceStatus"] == "pass"
    assert remote_deploy["preflightStatus"] == "pass"
    assert remote_deploy["remoteStatus"] == "pass"
    assert remote_deploy["importedAcceptanceCount"] == 2
    assert "Remote VPS Deploy" in dashboard
    assert "bootstrap pass" in dashboard
    assert "acceptance pass" in dashboard


def test_deployment_monitor_surfaces_remote_deploy_validation_blockers(tmp_path: Path, monkeypatch) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    deployment_dir = runtime / "artifacts" / "deployment"
    deployment_dir.mkdir(parents=True)
    (deployment_dir / "remote-vps-deploy-20260613T031000Z.json").write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "status": "fail",
                "createdAt": "2026-06-13T03:10:00Z",
                "host": "azureuser@<vm-public-ip>",
                "remoteProfile": "vps_public",
                "validation": {
                    "status": "fail",
                    "blockers": ["placeholder_host", "placeholder_repo_url"],
                },
                "bootstrap": None,
                "acceptance": None,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("GETINFO_RUNTIME_PROFILE", "local_dev")
    monkeypatch.setenv("GETINFO_HOME", str(runtime))

    server = GetInfoWebServer(("127.0.0.1", 0), repo)
    thread = _start_server(server)
    try:
        dashboard = server.render_dashboard().decode("utf-8")
        port = server.server_address[1]
        status, api_payload = _read_json_url(f"http://127.0.0.1:{port}/api/deployment-monitor")
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()

    assert status == 200
    remote_deploy = api_payload["remoteDeploy"]
    assert remote_deploy["status"] == "fail"
    assert remote_deploy["validationStatus"] == "fail"
    assert remote_deploy["validationBlockers"] == ["placeholder_host", "placeholder_repo_url"]
    assert "validation fail" in dashboard
    assert "placeholder_repo_url" in dashboard


def test_deployment_monitor_surfaces_remote_deploy_validate_only_as_non_production(tmp_path: Path, monkeypatch) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    deployment_dir = runtime / "artifacts" / "deployment"
    deployment_dir.mkdir(parents=True)
    (deployment_dir / "remote-vps-deploy-20260613T031500Z.json").write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "status": "validation_pass",
                "mode": "validate_only",
                "createdAt": "2026-06-13T03:15:00Z",
                "host": "azureuser@example.test",
                "remoteProfile": "vps_public",
                "validation": {"status": "pass", "blockers": []},
                "bootstrap": None,
                "acceptance": None,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("GETINFO_RUNTIME_PROFILE", "local_dev")
    monkeypatch.setenv("GETINFO_HOME", str(runtime))

    server = GetInfoWebServer(("127.0.0.1", 0), repo)
    thread = _start_server(server)
    try:
        dashboard = server.render_dashboard().decode("utf-8")
        port = server.server_address[1]
        status, api_payload = _read_json_url(f"http://127.0.0.1:{port}/api/deployment-monitor")
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()

    assert status == 200
    remote_deploy = api_payload["remoteDeploy"]
    assert remote_deploy["status"] == "validation_pass"
    assert remote_deploy["mode"] == "validate_only"
    assert remote_deploy["validationStatus"] == "pass"
    assert "validation_pass" in dashboard
    assert "validation pass" in dashboard
    assert "bootstrap pass" not in dashboard
    assert "acceptance pass" not in dashboard


def test_deployment_monitor_keeps_remote_deploy_production_proof_when_latest_is_validation(tmp_path: Path, monkeypatch) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    deployment_dir = runtime / "artifacts" / "deployment"
    deployment_dir.mkdir(parents=True)
    (deployment_dir / "remote-vps-deploy-20260613T031000Z.json").write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "status": "pass",
                "createdAt": "2026-06-13T03:10:00Z",
                "host": "azureuser@example.test",
                "remoteProfile": "vps_public",
                "bootstrap": {"status": "pass"},
                "acceptance": {
                    "status": "pass",
                    "preflight": {"status": "pass"},
                    "remote": {"status": "pass"},
                    "import": {"status": "pass", "importedCount": 2},
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (deployment_dir / "remote-vps-deploy-20260613T031500Z.json").write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "status": "validation_pass",
                "mode": "validate_only",
                "createdAt": "2026-06-13T03:15:00Z",
                "host": "azureuser@example.test",
                "remoteProfile": "vps_public",
                "validation": {"status": "pass", "blockers": []},
                "bootstrap": None,
                "acceptance": None,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("GETINFO_RUNTIME_PROFILE", "local_dev")
    monkeypatch.setenv("GETINFO_HOME", str(runtime))

    server = GetInfoWebServer(("127.0.0.1", 0), repo)
    thread = _start_server(server)
    try:
        dashboard = server.render_dashboard().decode("utf-8")
        port = server.server_address[1]
        status, api_payload = _read_json_url(f"http://127.0.0.1:{port}/api/deployment-monitor")
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()

    assert status == 200
    assert api_payload["remoteDeploy"]["status"] == "validation_pass"
    proof = api_payload["remoteDeployProductionProof"]
    assert proof["status"] == "pass"
    assert proof["bootstrapStatus"] == "pass"
    assert proof["acceptanceStatus"] == "pass"
    assert proof["importedAcceptanceCount"] == 2
    assert "Remote Deploy Production Proof" in dashboard
    assert "acceptance pass" in dashboard


def test_deployment_monitor_surfaces_latest_atlas_handoff(tmp_path: Path, monkeypatch) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    deployment_dir = runtime / "artifacts" / "deployment"
    deployment_dir.mkdir(parents=True)
    (deployment_dir / "atlas-handoff-20260613T040000Z.json").write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "status": "ready",
                "createdAt": "2026-06-13T04:00:00Z",
                "targetExecutor": "Atlas / ChatGPT Agent Mode",
                "subscription": "Azure for Students",
                "azure": {
                    "region": "East US 2",
                    "resourceGroup": "rg-getinformation-student-prod",
                    "vm": {"preferredSku": "Standard_B2ats_v2"},
                },
                "hardStops": {"monthlyEstimateUsd": 10},
                "commands": {
                    "localProofValidation": [
                        "python3 scripts/remote_acceptance_suite.py --validate-only --host azureuser@<vm-public-ip>"
                    ],
                    "localProofReturn": [
                        "python3 scripts/remote_acceptance_suite.py --host azureuser@<vm-public-ip>",
                        "python3 scripts/remote_vps_deploy.py --host azureuser@<vm-public-ip>",
                        "python3 scripts/goal_loop_status.py",
                    ]
                },
                "proofReturn": {
                    "preferredCommand": "remote_acceptance_suite",
                    "legacyCommand": "remote_vps_deploy",
                    "expectedArtifacts": [
                        "remote-acceptance-suite-*.json",
                        "remote-vps-deploy-*.json",
                        "remote-vps-acceptance-*.json",
                        "vps-acceptance-*.json",
                        "webui-remote-acceptance-*.json",
                    ],
                },
                "executionReadiness": {
                    "readyForExecution": False,
                    "blockers": ["placeholder_host", "missing_bundle"],
                },
                "webuiProof": {
                    "tunnelCommand": "ssh -N -L 8765:127.0.0.1:8765 -i ~/.ssh/getinfo_azure_ed25519 azureuser@<vm-public-ip>",
                    "acceptanceCommand": "python3 scripts/webui_remote_acceptance.py --profile vps_public --webui-url http://127.0.0.1:8765 --allow-loopback",
                },
                "operatorTaskPack": {
                    "executionMode": "sequential_proof_return",
                    "steps": [
                        {"id": "validate_local_inputs", "runOn": "local_mac"},
                        {"id": "run_remote_acceptance_suite", "runOn": "local_mac"},
                        {"id": "run_remote_vps_deploy", "runOn": "local_mac"},
                        {"id": "verify_deployment_proof", "runOn": "local_mac"},
                    ],
                    "completionGate": {
                        "command": "python3 scripts/remote_acceptance_suite.py --host azureuser@<vm-public-ip>",
                        "requiresCompleteProof": True,
                        "forbiddenSubstitutes": ["validate_only_receipt", "manual_screenshot_only"],
                    },
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("GETINFO_RUNTIME_PROFILE", "local_dev")
    monkeypatch.setenv("GETINFO_HOME", str(runtime))

    server = GetInfoWebServer(("127.0.0.1", 0), repo)
    thread = _start_server(server)
    try:
        dashboard = server.render_dashboard().decode("utf-8")
        port = server.server_address[1]
        status, api_payload = _read_json_url(f"http://127.0.0.1:{port}/api/deployment-monitor")
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()

    assert status == 200
    handoff = api_payload["atlasHandoff"]
    assert handoff["status"] == "ready"
    assert handoff["targetExecutor"] == "Atlas / ChatGPT Agent Mode"
    assert handoff["azureRegion"] == "East US 2"
    assert handoff["resourceGroup"] == "rg-getinformation-student-prod"
    assert handoff["vmSku"] == "Standard_B2ats_v2"
    assert handoff["monthlyEstimateUsd"] == 10
    assert handoff["preferredProofCommand"] == "remote_acceptance_suite"
    assert handoff["expectedArtifactCount"] == 5
    assert handoff["readyForExecution"] is False
    assert handoff["executionBlockers"] == ["placeholder_host", "missing_bundle"]
    assert "--validate-only" in handoff["localProofValidationCommand"]
    assert "scripts/remote_acceptance_suite.py" in handoff["localProofCommand"]
    assert "ssh -N -L 8765:127.0.0.1:8765" in handoff["webuiTunnelCommand"]
    assert "scripts/webui_remote_acceptance.py" in handoff["webuiAcceptanceCommand"]
    assert handoff["operatorTaskPack"] == {
        "executionMode": "sequential_proof_return",
        "stepCount": 4,
        "completionGateCommand": "python3 scripts/remote_acceptance_suite.py --host azureuser@<vm-public-ip>",
        "requiresCompleteProof": True,
        "forbiddenSubstitutes": ["validate_only_receipt", "manual_screenshot_only"],
    }
    assert "Atlas Handoff" in dashboard
    assert "placeholder_host" in dashboard
    assert "webui_remote_acceptance.py" in dashboard
    assert "--validate-only" in dashboard
    assert "remote_acceptance_suite" in dashboard
    assert "task pack sequential_proof_return" in dashboard
    assert "steps 4" in dashboard


def test_deployment_monitor_surfaces_latest_atlas_task_runner_receipt(tmp_path: Path, monkeypatch) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    deployment_dir = runtime / "artifacts" / "deployment"
    deployment_dir.mkdir(parents=True)
    (deployment_dir / "atlas-task-runner-20260613T041000Z.json").write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "status": "dry_run",
                "proofStatus": "not_proof",
                "createdAt": "2026-06-13T04:10:00Z",
                "executionMode": "sequential_proof_return",
                "selectedStep": {
                    "id": "validate_local_inputs",
                    "runOn": "local_mac",
                    "command": "python3 scripts/remote_vps_deploy.py --validate-only --host azureuser@<vm-public-ip>",
                    "successCriteria": ["command_exit_zero", "bundle_exists"],
                    "expectedArtifacts": [],
                },
                "executionReadiness": {
                    "readyForExecution": False,
                    "blockers": ["placeholder_host", "missing_ssh_key"],
                },
                "completionGate": {
                    "command": "python3 scripts/verify_deployment_proof.py artifacts/deployment --profile local_dev",
                    "requiresCompleteProof": True,
                    "forbiddenSubstitutes": ["validate_only_receipt", "local_acceptance_only"],
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("GETINFO_RUNTIME_PROFILE", "local_dev")
    monkeypatch.setenv("GETINFO_HOME", str(runtime))

    server = GetInfoWebServer(("127.0.0.1", 0), repo)
    thread = _start_server(server)
    try:
        dashboard = server.render_dashboard().decode("utf-8")
        port = server.server_address[1]
        status, api_payload = _read_json_url(f"http://127.0.0.1:{port}/api/deployment-monitor")
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()

    assert status == 200
    task_runner = api_payload["atlasTaskRunner"]
    assert task_runner["status"] == "dry_run"
    assert task_runner["proofStatus"] == "not_proof"
    assert task_runner["executionMode"] == "sequential_proof_return"
    assert task_runner["selectedStepId"] == "validate_local_inputs"
    assert task_runner["selectedStepRunOn"] == "local_mac"
    assert task_runner["readyForExecution"] is False
    assert task_runner["executionBlockers"] == ["placeholder_host", "missing_ssh_key"]
    assert task_runner["requiresCompleteProof"] is True
    assert task_runner["forbiddenSubstitutes"] == ["validate_only_receipt", "local_acceptance_only"]
    assert "Atlas Task Runner" in dashboard
    assert "not_proof" in dashboard
    assert "validate_local_inputs" in dashboard
    assert "placeholder_host" in dashboard


def test_deployment_monitor_surfaces_latest_deployment_next_action(tmp_path: Path, monkeypatch) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    deployment_dir = runtime / "artifacts" / "deployment"
    deployment_dir.mkdir(parents=True)
    (deployment_dir / "deployment-next-action-20260613T042000Z.json").write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "status": "waiting_for_inputs",
                "proofStatus": "not_proof",
                "createdAt": "2026-06-13T04:20:00Z",
                "dimensionId": "deployment_ops_migration",
                "missingEvidenceId": "remote_vps_single_receipt_complete",
                "command": "python3 scripts/remote_vps_deploy.py --host azureuser@<vm-public-ip> --repo-url <YOUR_REPO_URL>",
                "resolvedCommand": "python3 scripts/remote_vps_deploy.py --host azureuser@203.0.113.10 --repo-url https://example.test/getinformation-codex.git",
                "blockedByPlaceholders": True,
                "placeholders": ["<YOUR_REPO_URL>", "<vm-public-ip>"],
                "unresolvedPlaceholders": ["<YOUR_REPO_URL>", "<vm-public-ip>"],
                "appliedPlaceholderValues": {},
                "placeholderValueSources": {},
                "requiredExternalInputs": [
                    {
                        "placeholder": "<YOUR_REPO_URL>",
                        "label": "Repository URL",
                        "envNames": ["GETINFO_REPO_URL", "GETINFO_GIT_REPO_URL"],
                        "status": "missing",
                        "value": "",
                        "source": "",
                    },
                    {
                        "placeholder": "<vm-public-ip>",
                        "label": "Azure/VPS public IP",
                        "envNames": ["GETINFO_VM_PUBLIC_IP", "AZURE_VM_PUBLIC_IP", "GETINFO_VPS_PUBLIC_IP"],
                        "status": "missing",
                        "value": "",
                        "source": "",
                    },
                ],
                "envExportTemplate": "export GETINFO_REPO_URL=<YOUR_REPO_URL>\nexport GETINFO_VM_PUBLIC_IP=<vm-public-ip>",
                "envExportCommand": "",
                "azureProvisionInputs": [
                    {
                        "name": "GETINFO_SSH_SOURCE_CIDR",
                        "label": "Allowed SSH source CIDR",
                        "required": True,
                        "status": "missing",
                        "value": "",
                    }
                ],
                "operatorSequence": [
                    {
                        "id": "provision_azure_vm",
                        "title": "Provision Azure VM with locked-down SSH",
                        "runOn": "local_operator",
                        "command": "/tmp/deployment-next-action.azure-provision.sh",
                        "requiredEnv": ["GETINFO_AZURE_RESOURCE_GROUP", "GETINFO_AZURE_VM_NAME", "GETINFO_SSH_SOURCE_CIDR"],
                        "proofStatus": "not_proof",
                    },
                    {
                        "id": "deploy_runtime_and_import_remote_acceptance",
                        "title": "Deploy runtime bundle and import real VPS/WebUI acceptance artifacts",
                        "runOn": "local_operator",
                        "command": "/tmp/deployment-next-action.sh",
                        "expectedArtifacts": [
                            "artifacts/deployment/remote-vps-acceptance-*.json",
                            "artifacts/deployment/vps-acceptance-*.json",
                            "artifacts/deployment/webui-remote-acceptance-*.json",
                        ],
                        "proofStatus": "candidate_proof_after_success",
                    },
                    {
                        "id": "open_private_webui_tunnel",
                        "title": "Open a private SSH tunnel for the remote dashboard",
                        "runOn": "local_operator",
                        "command": "ssh -i /missing/key -N -L 8765:127.0.0.1:8765 azureuser@${GETINFO_VM_PUBLIC_IP}",
                        "expectedUrl": "http://127.0.0.1:8765",
                        "proofStatus": "not_proof",
                    },
                ],
                "shellRunbookPath": "/tmp/deployment-next-action.sh",
                "cloudInitPath": "/tmp/deployment-next-action.cloud-init.yaml",
                "azureProvisionRunbookPath": "/tmp/deployment-next-action.azure-provision.sh",
                "localPrerequisitesPassed": False,
                "localPrerequisites": [
                    {
                        "kind": "ssh_key",
                        "flag": "--ssh-key",
                        "path": "/missing/key",
                        "expected": "file",
                        "status": "missing",
                    }
                ],
                "missingLocalPrerequisites": [
                    {"kind": "ssh_key", "path": "/missing/key", "reason": "missing"}
                ],
                "localPrerequisiteRemediations": [
                    {
                        "kind": "ssh_key",
                        "path": "/missing/key",
                        "resolvedPath": "/missing/key",
                        "reason": "missing",
                        "command": "ssh-keygen -t ed25519 -C getinformation-azure -f /missing/key",
                    }
                ],
                "publicSshKey": "ssh-ed25519 AAAATEST getinformation-azure",
                "publicSshKeyPath": "/missing/key.pub",
                "nextAfterFailure": "Run the remediation command, then rerun scripts/goal_loop_status.py.",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("GETINFO_RUNTIME_PROFILE", "local_dev")
    monkeypatch.setenv("GETINFO_HOME", str(runtime))

    server = GetInfoWebServer(("127.0.0.1", 0), repo)
    thread = _start_server(server)
    try:
        dashboard = server.render_dashboard().decode("utf-8")
        port = server.server_address[1]
        status, api_payload = _read_json_url(f"http://127.0.0.1:{port}/api/deployment-monitor")
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()

    assert status == 200
    next_action = api_payload["deploymentNextAction"]
    assert next_action["status"] == "waiting_for_inputs"
    assert next_action["proofStatus"] == "not_proof"
    assert next_action["dimensionId"] == "deployment_ops_migration"
    assert next_action["missingEvidenceId"] == "remote_vps_single_receipt_complete"
    assert next_action["blockedByPlaceholders"] is True
    assert next_action["placeholders"] == ["<YOUR_REPO_URL>", "<vm-public-ip>"]
    assert next_action["localPrerequisitesPassed"] is False
    assert next_action["missingLocalPrerequisites"][0]["kind"] == "ssh_key"
    assert "ssh-keygen" in next_action["localPrerequisiteRemediations"][0]["command"]
    assert next_action["publicSshKey"] == "ssh-ed25519 AAAATEST getinformation-azure"
    assert next_action["publicSshKeyPath"] == "/missing/key.pub"
    assert next_action["requiredExternalInputs"][0]["placeholder"] == "<YOUR_REPO_URL>"
    assert next_action["requiredExternalInputs"][1]["envNames"][0] == "GETINFO_VM_PUBLIC_IP"
    assert next_action["azureProvisionInputs"][0]["name"] == "GETINFO_SSH_SOURCE_CIDR"
    assert next_action["operatorSequence"][0]["id"] == "provision_azure_vm"
    assert next_action["operatorSequence"][1]["id"] == "deploy_runtime_and_import_remote_acceptance"
    assert next_action["operatorSequence"][2]["id"] == "open_private_webui_tunnel"
    assert "export GETINFO_REPO_URL=<YOUR_REPO_URL>" in next_action["envExportTemplate"]
    assert next_action["shellRunbookPath"] == "/tmp/deployment-next-action.sh"
    assert next_action["cloudInitPath"] == "/tmp/deployment-next-action.cloud-init.yaml"
    assert next_action["azureProvisionRunbookPath"] == "/tmp/deployment-next-action.azure-provision.sh"
    assert "scripts/remote_vps_deploy.py" in next_action["command"]
    assert "203.0.113.10" in next_action["resolvedCommand"]
    assert "Deployment Next Action" in dashboard
    assert "remote_vps_single_receipt_complete" in dashboard
    assert "waiting_for_inputs" in dashboard
    assert "203.0.113.10" in dashboard
    assert "local prereqs false" in dashboard
    assert "ssh_key" in dashboard
    assert "ssh-keygen" in dashboard
    assert "ssh-ed25519 AAAATEST" in dashboard
    assert "Repository URL" in dashboard
    assert "open_private_webui_tunnel" in dashboard
    assert "8765:127.0.0.1:8765" in dashboard
    assert "GETINFO_VM_PUBLIC_IP" in dashboard
    assert "GETINFO_SSH_SOURCE_CIDR" in dashboard
    assert "/tmp/deployment-next-action.sh" in dashboard
    assert "/tmp/deployment-next-action.cloud-init.yaml" in dashboard
    assert "/tmp/deployment-next-action.azure-provision.sh" in dashboard
    assert "&lt;vm-public-ip&gt;" in dashboard


def test_deployment_monitor_surfaces_remote_runner_bootstrap_remediation(tmp_path: Path, monkeypatch) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    deployment_dir = runtime / "artifacts" / "deployment"
    deployment_dir.mkdir(parents=True)
    (deployment_dir / "remote-vps-acceptance-20260613T021000Z.json").write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "status": "fail",
                "createdAt": "2026-06-13T02:10:00Z",
                "host": "azureuser@example.test",
                "remoteProfile": "vps_public",
                "preflight": {"status": "fail", "stderr": "scripts/vps_acceptance.py missing"},
                "remote": None,
                "fetch": None,
                "import": None,
                "remediation": {
                    "kind": "remote_bootstrap_required",
                    "localBootstrapCommand": "python3 scripts/remote_vps_bootstrap.py --host azureuser@example.test --bundle <bundle>",
                    "bootstrapCommands": [
                        "git clone <YOUR_REPO_URL> /opt/getinformation/repo",
                        "python3 scripts/bootstrap_runtime.py --profile vps_public",
                    ],
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("GETINFO_RUNTIME_PROFILE", "local_dev")
    monkeypatch.setenv("GETINFO_HOME", str(runtime))

    server = GetInfoWebServer(("127.0.0.1", 0), repo)
    thread = _start_server(server)
    try:
        dashboard = server.render_dashboard().decode("utf-8")
        port = server.server_address[1]
        status, api_payload = _read_json_url(f"http://127.0.0.1:{port}/api/deployment-monitor")
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()

    assert status == 200
    remote_runner = api_payload["remoteRunner"]
    assert remote_runner["status"] == "fail"
    assert remote_runner["remediationKind"] == "remote_bootstrap_required"
    assert "scripts/remote_vps_bootstrap.py" in remote_runner["localBootstrapCommand"]
    assert remote_runner["remediationCommandCount"] == 2
    assert "remote_bootstrap_required" in dashboard
    assert "scripts/remote_vps_bootstrap.py" in dashboard


def test_deployment_monitor_surfaces_goal_loop_production_gate_gaps(tmp_path: Path, monkeypatch) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    (repo / "config").mkdir(parents=True)
    (repo / "docs").mkdir(parents=True)
    (repo / "docs" / "ready.md").write_text("# ready\n", encoding="utf-8")
    (repo / "config" / "goal-loop.yaml").write_text(
        json.dumps(
            {
                "goal_id": "webui_deployment_gate_test",
                "dimensions": [
                    {
                        "id": "deployment_ops_migration",
                        "label": "Deployment / Ops / Migration",
                        "priority": "P0",
                        "target_status": "production_ready",
                        "phase_gates": {
                            "scaffolded": [{"id": "runbook", "kind": "path_exists", "path": "docs/ready.md"}],
                            "implemented": [{"id": "runtime", "kind": "path_exists", "path": "docs/ready.md"}],
                            "tested": [{"id": "tests", "kind": "path_exists", "path": "docs/ready.md"}],
                            "exercised_end_to_end": [{"id": "dry_run", "kind": "path_exists", "path": "docs/ready.md"}],
                            "production_ready": [
                                {
                                    "id": "deployment_proof_verification_complete",
                                    "kind": "json_fields_match",
                                    "path": "artifacts/deployment/deployment-proof-verification-*.json",
                                    "conditions": [
                                        {"field": "status", "equals": "pass"},
                                        {"field": "completeProof", "equals": True},
                                    ],
                                },
                                {
                                    "id": "remote_vps_single_receipt_complete",
                                    "kind": "json_fields_match",
                                    "path": "artifacts/deployment/remote-vps-acceptance-*.json",
                                    "conditions": [
                                        {"field": "status", "equals": "pass"},
                                        {"field": "preflight.status", "equals": "pass"},
                                        {"field": "remote.status", "equals": "pass"},
                                        {"field": "import.importedCount", "min": 2},
                                    ],
                                },
                                {
                                    "id": "vps_acceptance_single_artifact",
                                    "kind": "json_fields_match",
                                    "path": "artifacts/deployment/vps-acceptance-*.json",
                                    "conditions": [
                                        {"field": "status", "equals": "pass"},
                                        {"field": "profile", "equals": "vps_public"},
                                    ],
                                },
                                {
                                    "id": "remote_vps_acceptance_receipt_passed",
                                    "kind": "json_field_equals",
                                    "path": "artifacts/deployment/remote-vps-acceptance-*.json",
                                    "field": "status",
                                    "equals": "pass",
                                },
                                {
                                    "id": "report_push_notification_sent",
                                    "kind": "json_field_equals",
                                    "path": "artifacts/notifications/report-*.json",
                                    "field": "notification.status",
                                    "equals": "sent",
                                },
                                {
                                    "id": "runtime_restore_acceptance_passed",
                                    "kind": "json_field_equals",
                                    "path": "artifacts/deployment/restore-acceptance-*.json",
                                    "field": "status",
                                    "equals": "pass",
                                }
                            ],
                        },
                    },
                    {
                        "id": "webui_monitoring",
                        "label": "WebUI Monitoring",
                        "priority": "P0",
                        "target_status": "production_ready",
                        "phase_gates": {
                            "scaffolded": [{"id": "webui_doc", "kind": "path_exists", "path": "docs/ready.md"}],
                            "implemented": [{"id": "webui_server", "kind": "path_exists", "path": "docs/ready.md"}],
                            "tested": [{"id": "webui_tests", "kind": "path_exists", "path": "docs/ready.md"}],
                            "exercised_end_to_end": [{"id": "webui_local", "kind": "path_exists", "path": "docs/ready.md"}],
                            "production_ready": [
                                {
                                    "id": "webui_remote_acceptance_single_artifact",
                                    "kind": "json_fields_match",
                                    "path": "artifacts/deployment/webui-remote-acceptance-*.json",
                                    "conditions": [
                                        {"field": "status", "equals": "pass"},
                                        {"field": "profile", "equals": "vps_public"},
                                    ],
                                },
                                {
                                    "id": "webui_remote_acceptance_artifact",
                                    "kind": "json_field_equals",
                                    "path": "artifacts/deployment/webui-remote-acceptance-*.json",
                                    "field": "status",
                                    "equals": "pass",
                                }
                            ],
                        },
                    },
                ],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("GETINFO_RUNTIME_PROFILE", "local_dev")
    monkeypatch.setenv("GETINFO_HOME", str(runtime))

    server = GetInfoWebServer(("127.0.0.1", 0), repo)
    thread = _start_server(server)
    try:
        dashboard = server.render_dashboard().decode("utf-8")
        port = server.server_address[1]
        status, api_payload = _read_json_url(f"http://127.0.0.1:{port}/api/deployment-monitor")
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()

    assert status == 200
    gates = api_payload["productionGates"]
    assert gates["status"] == "missing"
    assert gates["missingCount"] == 8
    assert gates["dimensions"]["deployment_ops_migration"]["currentStatus"] == "exercised_end_to_end"
    assert gates["dimensions"]["deployment_ops_migration"]["missingEvidence"][0]["id"] == "deployment_proof_verification_complete"
    assert gates["dimensions"]["deployment_ops_migration"]["missingEvidence"][0]["sameFileRequired"] is True
    assert gates["dimensions"]["deployment_ops_migration"]["missingEvidence"][0]["conditionCount"] == 2
    assert gates["dimensions"]["deployment_ops_migration"]["missingEvidence"][0]["conditions"][-1] == {
        "field": "completeProof",
        "equals": True,
    }
    assert "scripts/verify_deployment_proof.py" in gates["dimensions"]["deployment_ops_migration"]["missingEvidence"][0]["remediationCommand"]
    assert gates["dimensions"]["deployment_ops_migration"]["missingEvidence"][1]["id"] == "remote_vps_single_receipt_complete"
    assert gates["dimensions"]["deployment_ops_migration"]["missingEvidence"][1]["sameFileRequired"] is True
    assert gates["dimensions"]["deployment_ops_migration"]["missingEvidence"][1]["conditionCount"] == 4
    assert "scripts/remote_vps_deploy.py" in gates["dimensions"]["deployment_ops_migration"]["missingEvidence"][1]["remediationCommand"]
    assert "--bundle" in gates["dimensions"]["deployment_ops_migration"]["missingEvidence"][1]["remediationCommand"]
    assert "--repo-url" in gates["dimensions"]["deployment_ops_migration"]["missingEvidence"][1]["remediationCommand"]
    assert gates["dimensions"]["deployment_ops_migration"]["missingEvidence"][2]["id"] == "vps_acceptance_single_artifact"
    assert gates["dimensions"]["deployment_ops_migration"]["missingEvidence"][2]["sameFileRequired"] is True
    assert gates["dimensions"]["deployment_ops_migration"]["missingEvidence"][2]["conditionCount"] == 2
    assert "scripts/vps_acceptance.py" in gates["dimensions"]["deployment_ops_migration"]["missingEvidence"][2]["remediationCommand"]
    assert "--require-webui" in gates["dimensions"]["deployment_ops_migration"]["missingEvidence"][2]["remediationCommand"]
    assert gates["dimensions"]["deployment_ops_migration"]["missingEvidence"][3]["id"] == "remote_vps_acceptance_receipt_passed"
    assert gates["dimensions"]["deployment_ops_migration"]["missingEvidence"][4]["id"] == "report_push_notification_sent"
    assert "scripts/notify_latest_report.py" in gates["dimensions"]["deployment_ops_migration"]["missingEvidence"][4]["remediationCommand"]
    assert gates["dimensions"]["deployment_ops_migration"]["missingEvidence"][5]["id"] == "runtime_restore_acceptance_passed"
    assert "scripts/restore_acceptance.py" in gates["dimensions"]["deployment_ops_migration"]["missingEvidence"][5]["remediationCommand"]
    assert "--bundle" in gates["dimensions"]["deployment_ops_migration"]["missingEvidence"][5]["remediationCommand"]
    assert gates["dimensions"]["webui_monitoring"]["missingEvidence"][0]["id"] == "webui_remote_acceptance_single_artifact"
    assert gates["dimensions"]["webui_monitoring"]["missingEvidence"][0]["sameFileRequired"] is True
    assert gates["dimensions"]["webui_monitoring"]["missingEvidence"][0]["conditionCount"] == 2
    assert "scripts/vps_acceptance.py" in gates["dimensions"]["webui_monitoring"]["missingEvidence"][0]["remediationCommand"]
    assert "--require-webui" in gates["dimensions"]["webui_monitoring"]["missingEvidence"][0]["remediationCommand"]
    assert gates["dimensions"]["webui_monitoring"]["missingEvidence"][1]["id"] == "webui_remote_acceptance_artifact"
    assert "Production Gate Gaps" in dashboard
    assert "deployment_proof_verification_complete" in dashboard
    assert "remote_vps_single_receipt_complete" in dashboard
    assert "same-file remote acceptance" in dashboard
    assert "vps_acceptance_single_artifact" in dashboard
    assert "webui_remote_acceptance_single_artifact" in dashboard
    assert "webui_remote_acceptance_artifact" in dashboard
    assert "scripts/remote_vps_deploy.py" in dashboard


def test_latest_report_api_returns_metadata_and_optional_body(tmp_path: Path, monkeypatch) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    report_dir = runtime / "artifacts" / "reports" / "2026-06-12"
    report_dir.mkdir(parents=True)
    (report_dir / "ai-daily-brief.obsidian-private.zh.md").write_text(
        "# AI Daily Brief — 2026-06-12\n\nPrivate report body.\n",
        encoding="utf-8",
    )
    gate_dir = runtime / "artifacts" / "runs" / "2026-06-12" / "daily_heavy_report_gate"
    gate_dir.mkdir(parents=True)
    (gate_dir / "report-promotion-gate.json").write_text(
        json.dumps(
            {
                "summary": {
                    "analysisReadySignalCount": 0,
                    "promotedSignalEventCount": 0,
                    "gatedWatchlistCount": 3,
                    "repairTaskCount": 7,
                },
                "repairExecutionPlan": {
                    "status": "repair_needed",
                    "recordInsightRepairCount": 3,
                    "taskTypeCounts": {"record_insight_repair": 3},
                    "credentialReadiness": {"cpa": False, "gemini": True, "brave": False},
                    "nextContractSteps": [
                        "exploration.schedule generated_by=daily_heavy_record_insight",
                        "daily_heavy.analyze ai_mode=dynamic",
                    ],
                    "blockedHints": ["CPA_API_KEY missing for high-reasoning critique"],
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("GETINFO_RUNTIME_PROFILE", "vps_public")
    monkeypatch.setenv("GETINFO_HOME", str(runtime))
    monkeypatch.setenv("GETINFO_REPORT_ROOT", str(runtime / "artifacts" / "reports"))
    monkeypatch.setenv("GETINFO_ARTIFACT_ROOT", str(runtime / "artifacts" / "runs"))

    server = GetInfoWebServer(("127.0.0.1", 0), repo)
    thread = _start_server(server)
    try:
        port = server.server_address[1]
        metadata_status, metadata = _read_json_url(f"http://127.0.0.1:{port}/api/latest-report")
        body_status, with_body = _read_json_url(f"http://127.0.0.1:{port}/api/latest-report?include_body=1")
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()

    assert metadata_status == 200
    assert metadata["status"] == "ready"
    assert metadata["report"]["title"] == "AI Daily Brief — 2026-06-12"
    assert metadata["report"]["relativePath"] == "2026-06-12/ai-daily-brief.obsidian-private.zh.md"
    gate = metadata["report"]["qualityGate"]
    assert gate["status"] == "repair_needed"
    assert gate["summary"]["gatedWatchlistCount"] == 3
    assert gate["repairExecutionPlan"]["recordInsightRepairCount"] == 3
    assert gate["repairExecutionPlan"]["missingCredentials"] == ["cpa", "brave"]
    assert "daily_heavy.analyze ai_mode=dynamic" in gate["nextContractSteps"]
    assert "body" not in metadata["report"]
    assert body_status == 200
    assert with_body["report"]["body"].endswith("Private report body.\n")


def test_runtime_doctor_api_returns_machine_readable_status(tmp_path: Path, monkeypatch) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    _write_healthy_runtime(runtime)
    monkeypatch.setenv("GETINFO_RUNTIME_PROFILE", "vps_public")
    monkeypatch.setenv("GETINFO_HOME", str(runtime))

    server = GetInfoWebServer(("127.0.0.1", 0), repo)
    thread = _start_server(server)
    try:
        port = server.server_address[1]
        status, payload = _read_json_url(f"http://127.0.0.1:{port}/api/runtime-doctor")
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()

    assert status == 200
    assert payload["deployment"]["status"] == "pass"
    assert payload["health"]["status"] == "pass"
    assert payload["health"]["failedChecks"] == []
    assert payload["health"]["checkCount"] >= 1


def test_healthz_can_fail_on_missing_runtime_health(tmp_path: Path, monkeypatch) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "empty-runtime"
    monkeypatch.setenv("GETINFO_RUNTIME_PROFILE", "vps_public")
    monkeypatch.setenv("GETINFO_HOME", str(runtime))

    server = GetInfoWebServer(("127.0.0.1", 0), repo)
    thread = _start_server(server)
    try:
        port = server.server_address[1]
        try:
            _read_json_url(f"http://127.0.0.1:{port}/healthz?include_health=1")
        except urllib.error.HTTPError as exc:
            status = exc.code
            payload = json.loads(exc.read().decode("utf-8"))
        else:  # pragma: no cover - keeps the assertion message precise on unexpected success
            raise AssertionError("healthz should fail when include_health=1 and runtime artifacts are missing")
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()

    assert status == 503
    assert payload["status"] == "fail"
    assert payload["deployment"] == "pass"
    assert payload["health"] == "fail"
    assert "health.latest_report" in payload["failedChecks"]
