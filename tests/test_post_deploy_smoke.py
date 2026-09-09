from __future__ import annotations

import json
import subprocess
import sys
import threading
from pathlib import Path

from getinfo.runtime.post_deploy import run_post_deploy_smoke
from getinfo.webui.server import GetInfoWebServer


def _start_server(server: GetInfoWebServer) -> threading.Thread:
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return thread


def _write_healthy_runtime(runtime: Path) -> None:
    run_dir = runtime / "artifacts" / "runs" / "2026-06-12" / "run_post_deploy_health"
    report_dir = runtime / "artifacts" / "reports" / "2026-06-12"
    backup_dir = runtime / "backups" / "runtime-bundles"
    (runtime / "data").mkdir(parents=True)
    (runtime / "data" / "runtime.sqlite").write_bytes(b"sqlite-placeholder")
    run_dir.mkdir(parents=True)
    (run_dir / "trace.jsonl").write_text('{"event":"run.finished"}\n', encoding="utf-8")
    (run_dir / "run.sqlite").write_bytes(b"sqlite-placeholder")
    report_dir.mkdir(parents=True)
    (report_dir / "ai-daily-brief.obsidian-private.zh.md").write_text(
        "# AI Daily Brief — 2026-06-12\n\nReady for deployment smoke.\n",
        encoding="utf-8",
    )
    backup_dir.mkdir(parents=True)
    (backup_dir / "getinformation-runtime-20260612T010203Z.tar.gz").write_bytes(b"bundle")


def test_post_deploy_script_help_bootstraps_repo_src_without_pythonpath() -> None:
    repo = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, "scripts/post_deploy_smoke.py", "--help"],
        cwd=repo,
        env={"PATH": "/usr/bin:/bin"},
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0
    assert "--webui-url" in result.stdout
    assert "--require-webui" in result.stdout


def test_post_deploy_smoke_writes_artifact_and_skips_optional_checks(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"

    result = run_post_deploy_smoke(
        profile_name="vps_public",
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "vps_public"},
        include_health=False,
        webui_url=None,
        require_webui=False,
        timestamp="2026-06-12T03:04:05Z",
    )

    assert result["status"] == "pass"
    assert result["artifactPath"].endswith("artifacts/deployment/post-deploy-20260612T030405Z.json")
    artifact = Path(result["artifactPath"])
    assert artifact.exists()
    persisted = json.loads(artifact.read_text(encoding="utf-8"))
    checks = {check["id"]: check for check in persisted["checks"]}
    assert checks["deployment.doctor"]["status"] == "pass"
    assert checks["runtime.health"]["status"] == "skipped"
    assert checks["webui.runtime_doctor"]["status"] == "skipped"
    assert checks["webui.latest_report"]["status"] == "skipped"


def test_post_deploy_smoke_checks_webui_endpoints_when_required(tmp_path: Path, monkeypatch) -> None:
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
        result = run_post_deploy_smoke(
            profile_name="vps_public",
            repo_root=repo,
            env=env,
            include_health=True,
            webui_url=f"http://127.0.0.1:{port}",
            require_webui=True,
            timestamp="2026-06-12T03:04:05Z",
        )
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()

    assert result["status"] == "pass"
    checks = {check["id"]: check for check in result["checks"]}
    assert checks["runtime.health"]["status"] == "pass"
    assert checks["webui.runtime_doctor"]["status"] == "pass"
    assert checks["webui.ops_feed"]["status"] == "pass"
    assert checks["webui.latest_report"]["status"] == "pass"
    assert checks["webui.healthz"]["status"] == "pass"


def test_post_deploy_smoke_fails_when_required_webui_is_unreachable(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"

    result = run_post_deploy_smoke(
        profile_name="vps_public",
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "vps_public"},
        include_health=False,
        webui_url="http://127.0.0.1:9",
        require_webui=True,
        timestamp="2026-06-12T03:04:05Z",
    )

    assert result["status"] == "fail"
    checks = {check["id"]: check for check in result["checks"]}
    assert checks["webui.runtime_doctor"]["status"] == "fail"
