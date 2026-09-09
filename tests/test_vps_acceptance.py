from __future__ import annotations

import json
import threading
from pathlib import Path

from getinfo.runtime.vps_acceptance import run_vps_acceptance
from getinfo.webui.server import GetInfoWebServer


def _command_resolver(missing: set[str] | None = None):
    missing = missing or set()

    def resolve(command: str) -> str | None:
        if command in missing:
            return None
        return f"/usr/bin/{command}"

    return resolve


def _linux_systemd_host_probe() -> dict[str, object]:
    return {
        "system": "Linux",
        "hasSystemdRuntime": True,
        "machineIdPresent": True,
    }


def _darwin_host_probe() -> dict[str, object]:
    return {
        "system": "Darwin",
        "hasSystemdRuntime": False,
        "machineIdPresent": False,
    }


def _start_server(server: GetInfoWebServer) -> threading.Thread:
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return thread


def _write_healthy_vps_runtime(runtime: Path, *, include_source_coverage: bool = False) -> None:
    run_dir = runtime / "artifacts" / "runs" / "2026-06-13" / "vps_acceptance_health"
    report_dir = runtime / "artifacts" / "reports" / "2026-06-13"
    backup_dir = runtime / "backups" / "runtime-bundles"
    env_file = runtime / "secrets" / "env" / "getinformation.env"
    env_file.parent.mkdir(parents=True)
    env_file.write_text('GETINFO_RUNTIME_PROFILE="vps_public"\n', encoding="utf-8")
    env_file.chmod(0o600)
    (runtime / "data").mkdir(parents=True)
    (runtime / "data" / "runtime.sqlite").write_bytes(b"sqlite-placeholder")
    run_dir.mkdir(parents=True)
    (run_dir / "trace.jsonl").write_text('{"event":"run.finished"}\n', encoding="utf-8")
    (run_dir / "run.sqlite").write_bytes(b"sqlite-placeholder")
    if include_source_coverage:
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
                    "failed_source_count": 0,
                }
            ),
            encoding="utf-8",
        )
    report_dir.mkdir(parents=True)
    (report_dir / "ai-daily-brief.obsidian-private.zh.md").write_text(
        "# AI Daily Brief — 2026-06-13\n\nVPS acceptance-ready report.\n",
        encoding="utf-8",
    )
    backup_dir.mkdir(parents=True)
    (backup_dir / "getinformation-runtime-20260613T010203Z.tar.gz").write_bytes(b"bundle")


def test_vps_acceptance_requires_vps_profile(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"

    result = run_vps_acceptance(
        profile_name="local_dev",
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "local_dev"},
        command_resolver=_command_resolver(),
        timestamp="2026-06-13T07:10:00Z",
    )

    assert result["status"] == "fail"
    checks = {check["id"]: check for check in result["checks"]}
    assert checks["vps.profile"]["status"] == "fail"
    assert "systemd_timers" in checks["vps.profile"]["reason"]
    assert result["artifactPath"].endswith("artifacts/deployment/vps-acceptance-20260613T071000Z.json")


def test_vps_acceptance_passes_when_vps_runtime_is_healthy(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    _write_healthy_vps_runtime(runtime, include_source_coverage=True)

    result = run_vps_acceptance(
        profile_name="vps_public",
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "vps_public"},
        command_resolver=_command_resolver(),
        host_probe=_linux_systemd_host_probe,
        timestamp="2026-06-13T07:11:00Z",
    )

    assert result["status"] == "pass"
    assert result["profile"] == "vps_public"
    assert result["deployment"]["status"] == "pass"
    checks = {check["id"]: check["status"] for check in result["checks"]}
    assert checks["vps.profile"] == "pass"
    assert checks["vps.systemd_capability"] == "pass"
    assert checks["vps.health_artifacts"] == "pass"
    assert checks["vps.public_source_coverage"] == "pass"
    artifact = Path(result["artifactPath"])
    assert artifact.name == "vps-acceptance-20260613T071100Z.json"
    persisted = json.loads(artifact.read_text(encoding="utf-8"))
    assert persisted["status"] == "pass"
    assert persisted["deployment"]["status"] == "pass"


def test_vps_acceptance_requires_real_public_source_coverage_artifact(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    _write_healthy_vps_runtime(runtime)

    result = run_vps_acceptance(
        profile_name="vps_public",
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "vps_public"},
        command_resolver=_command_resolver(),
        host_probe=_linux_systemd_host_probe,
        timestamp="2026-06-13T07:14:00Z",
    )

    checks = {check["id"]: check for check in result["checks"]}
    assert result["status"] == "fail"
    assert checks["vps.public_source_coverage"]["status"] == "fail"
    assert "source-coverage.json" in checks["vps.public_source_coverage"]["reason"]


def test_vps_acceptance_with_required_webui_writes_remote_webui_acceptance_artifact(tmp_path: Path, monkeypatch) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    _write_healthy_vps_runtime(runtime, include_source_coverage=True)
    env = {"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "vps_public"}
    monkeypatch.setenv("GETINFO_HOME", str(runtime))
    monkeypatch.setenv("GETINFO_RUNTIME_PROFILE", "vps_public")

    server = GetInfoWebServer(("127.0.0.1", 0), repo)
    thread = _start_server(server)
    try:
        port = server.server_address[1]
        result = run_vps_acceptance(
            profile_name="vps_public",
            repo_root=repo,
            env=env,
            command_resolver=_command_resolver(),
            host_probe=_linux_systemd_host_probe,
            webui_url=f"http://127.0.0.1:{port}",
            require_webui=True,
            timestamp="2026-06-13T07:13:00Z",
        )
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()

    assert result["status"] == "pass"
    assert result["webuiRemoteAcceptance"]["status"] == "pass"
    webui_artifact = Path(result["webuiRemoteAcceptance"]["artifactPath"])
    assert webui_artifact.name == "webui-remote-acceptance-20260613T071300Z.json"
    assert webui_artifact.exists()
    persisted = json.loads(webui_artifact.read_text(encoding="utf-8"))
    assert persisted["status"] == "pass"
    assert persisted["profile"] == "vps_public"
    assert persisted["allowLoopback"] is True


def test_vps_acceptance_fails_when_not_running_on_linux_systemd_host(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    _write_healthy_vps_runtime(runtime)

    result = run_vps_acceptance(
        profile_name="vps_public",
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "vps_public"},
        command_resolver=_command_resolver(),
        host_probe=_darwin_host_probe,
        timestamp="2026-06-13T07:12:00Z",
    )

    assert result["status"] == "fail"
    checks = {check["id"]: check for check in result["checks"]}
    assert checks["vps.host_identity"]["status"] == "fail"
    assert "Linux systemd" in checks["vps.host_identity"]["reason"]
