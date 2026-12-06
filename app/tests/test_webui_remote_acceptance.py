from __future__ import annotations

import json
import subprocess
import sys
import threading
from pathlib import Path

from getinfo.runtime.webui_remote_acceptance import run_webui_remote_acceptance
from getinfo.webui.server import GetInfoWebServer


def _start_server(server: GetInfoWebServer) -> threading.Thread:
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return thread


def _write_healthy_runtime(runtime: Path) -> None:
    run_dir = runtime / "artifacts" / "runs" / "2026-06-13" / "webui_remote_health"
    report_dir = runtime / "artifacts" / "reports" / "2026-06-13"
    backup_dir = runtime / "backups" / "runtime-bundles"
    (runtime / "data").mkdir(parents=True)
    (runtime / "data" / "runtime.sqlite").write_bytes(b"sqlite-placeholder")
    run_dir.mkdir(parents=True)
    (run_dir / "trace.jsonl").write_text('{"event":"run.finished"}\n', encoding="utf-8")
    (run_dir / "run.sqlite").write_bytes(b"sqlite-placeholder")
    (run_dir / "source-coverage.json").write_text(
        json.dumps(
            {
                "status": "pass",
                "collector": "source_coverage",
                "dry_run": False,
                "source_count": 18,
                "source_type_count": 9,
                "event_count": 21,
                "event_source_count": 18,
            }
        ),
        encoding="utf-8",
    )
    report_dir.mkdir(parents=True)
    (report_dir / "ai-daily-brief.obsidian-private.zh.md").write_text(
        "# AI Daily Brief — 2026-06-13\n\nRemote WebUI acceptance report.\n",
        encoding="utf-8",
    )
    backup_dir.mkdir(parents=True)
    (backup_dir / "getinformation-runtime-20260613T010203Z.tar.gz").write_bytes(b"bundle")


def test_webui_remote_acceptance_passes_against_reachable_webui(tmp_path: Path, monkeypatch) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    _write_healthy_runtime(runtime)
    env = {"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "vps_public"}
    monkeypatch.setenv("GETINFO_HOME", str(runtime))
    monkeypatch.setenv("GETINFO_RUNTIME_PROFILE", "vps_public")

    server = GetInfoWebServer(("127.0.0.1", 0), repo)
    thread = _start_server(server)
    try:
        port = server.server_address[1]
        result = run_webui_remote_acceptance(
            profile_name="vps_public",
            repo_root=repo,
            env=env,
            webui_url=f"http://127.0.0.1:{port}",
            allow_loopback=True,
            timestamp="2026-06-13T11:10:00Z",
        )
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()

    assert result["status"] == "pass"
    assert result["profile"] == "vps_public"
    assert result["webuiUrl"].startswith("http://127.0.0.1:")
    assert result["artifactPath"].endswith("artifacts/deployment/webui-remote-acceptance-20260613T111000Z.json")
    checks = {check["id"]: check["status"] for check in result["checks"]}
    assert checks == {
        "webui_remote.profile": "pass",
        "webui_remote.url_scope": "pass",
        "webui_remote.runtime_doctor": "pass",
        "webui_remote.ops_feed": "pass",
        "webui_remote.latest_report": "pass",
        "webui_remote.source_monitor": "pass",
        "webui_remote.healthz": "pass",
    }
    persisted = json.loads(Path(result["artifactPath"]).read_text(encoding="utf-8"))
    assert persisted["status"] == "pass"
    assert persisted["endpointSummary"]["passed"] == 5


def test_webui_remote_acceptance_fails_when_loopback_is_not_allowed(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"

    result = run_webui_remote_acceptance(
        profile_name="vps_public",
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "vps_public"},
        webui_url="http://127.0.0.1:8765",
        allow_loopback=False,
        timestamp="2026-06-13T11:11:00Z",
    )

    assert result["status"] == "fail"
    checks = {check["id"]: check for check in result["checks"]}
    assert checks["webui_remote.url_scope"]["status"] == "fail"
    assert "loopback" in checks["webui_remote.url_scope"]["reason"]


def test_webui_remote_acceptance_fails_when_required_endpoint_unreachable(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"

    result = run_webui_remote_acceptance(
        profile_name="vps_public",
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "vps_public"},
        webui_url="http://127.0.0.1:9",
        allow_loopback=True,
        timestamp="2026-06-13T11:12:00Z",
    )

    assert result["status"] == "fail"
    checks = {check["id"]: check for check in result["checks"]}
    assert checks["webui_remote.runtime_doctor"]["status"] == "fail"
    assert checks["webui_remote.latest_report"]["status"] == "fail"


def test_webui_remote_acceptance_script_help_bootstraps_repo_src_without_pythonpath() -> None:
    repo = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, "scripts/webui_remote_acceptance.py", "--help"],
        cwd=repo,
        env={"PATH": "/usr/bin:/bin"},
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0
    assert "--webui-url" in result.stdout
    assert "--allow-loopback" in result.stdout
