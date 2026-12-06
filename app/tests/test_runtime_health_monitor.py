from __future__ import annotations

import json
import urllib.request
from pathlib import Path

from getinfo.runtime.health_monitor import run_runtime_health_monitor


def _healthy_runtime(runtime: Path) -> None:
    run_dir = runtime / "artifacts" / "runs" / "2026-06-11" / "run_health"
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
        json.dumps(
            {
                "status": "pass",
                "host": "info",
                "profile": "local_dev",
                "returncode": 0,
            }
        ),
        encoding="utf-8",
    )
    backup_dir.mkdir(parents=True)
    (backup_dir / "getinformation-runtime-20260611T010203Z.tar.gz").write_bytes(b"bundle")


def test_runtime_health_monitor_writes_failed_artifact_without_webhook(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"

    result = run_runtime_health_monitor(
        profile_name="vps_public",
        env={
            "GETINFO_HOME": str(runtime),
            "GETINFO_RUNTIME_PROFILE": "vps_public",
            "GETINFO_REQUIRE_REMOTE_VPS_PROBE": "1",
        },
        repo_root=repo,
        timestamp="2026-06-12T01:02:03Z",
    )

    artifact = Path(result["artifact_path"])
    saved = json.loads(artifact.read_text(encoding="utf-8"))
    assert result["status"] == "fail"
    assert artifact == runtime / "artifacts" / "health" / "health-20260612T010203Z.json"
    assert saved["status"] == "fail"
    assert saved["notification"]["status"] == "skipped_no_webhook"
    assert "health.latest_report" in {check["id"] for check in saved["failedChecks"]}
    assert saved["repairProposals"]["status"] == "proposal_created"
    repair_paths = sorted((runtime / "artifacts" / "evolution" / "runtime-repairs").glob("*.json"))
    assert repair_paths
    repair = json.loads(repair_paths[0].read_text(encoding="utf-8"))
    assert repair["targetType"] == "runtime_health_repair"
    assert repair["requiresHumanApproval"] is True
    assert repair["productionMutationAllowed"] is False


def test_runtime_health_monitor_sends_feishu_on_failure(tmp_path: Path, monkeypatch) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    calls: list[dict] = []

    def fake_urlopen(request, timeout=0):  # type: ignore[no-untyped-def]
        calls.append(
            {
                "url": request.full_url,
                "body": json.loads(request.data.decode("utf-8")),
                "timeout": timeout,
            }
        )

        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *args):  # type: ignore[no-untyped-def]
                return False

            def read(self) -> bytes:
                return b'{"StatusCode":0}'

        return Response()

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    result = run_runtime_health_monitor(
        profile_name="vps_public",
        env={
            "GETINFO_HOME": str(runtime),
            "GETINFO_RUNTIME_PROFILE": "vps_public",
            "FEISHU_WEBHOOK_URL": "https://open.feishu.cn/open-apis/bot/v2/hook/test",
        },
        repo_root=repo,
        timestamp="2026-06-12T01:02:03Z",
    )

    assert result["notification"]["status"] == "sent"
    assert calls
    assert calls[0]["url"].endswith("/test")
    assert calls[0]["body"]["msg_type"] == "text"
    assert "GetInformation runtime health failed" in calls[0]["body"]["content"]["text"]
    assert "health.latest_report" in calls[0]["body"]["content"]["text"]


def test_runtime_health_monitor_throttles_repeated_identical_failures(tmp_path: Path, monkeypatch) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    calls: list[dict] = []

    def fake_urlopen(request, timeout=0):  # type: ignore[no-untyped-def]
        calls.append(json.loads(request.data.decode("utf-8")))

        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *args):  # type: ignore[no-untyped-def]
                return False

            def read(self) -> bytes:
                return b'{"StatusCode":0}'

        return Response()

    env = {
        "GETINFO_HOME": str(runtime),
        "GETINFO_RUNTIME_PROFILE": "vps_public",
        "FEISHU_WEBHOOK_URL": "https://open.feishu.cn/open-apis/bot/v2/hook/test",
    }
    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    first = run_runtime_health_monitor(
        profile_name="vps_public",
        env=env,
        repo_root=repo,
        timestamp="2026-06-12T01:02:03Z",
    )
    second = run_runtime_health_monitor(
        profile_name="vps_public",
        env=env,
        repo_root=repo,
        timestamp="2026-06-12T02:02:03Z",
    )

    assert first["notification"]["status"] == "sent"
    assert second["notification"]["status"] == "skipped_cooldown"
    assert len(calls) == 1
    assert (runtime / "artifacts" / "health" / "health-monitor-state.json").exists()
    assert Path(second["artifact_path"]).exists()


def test_runtime_health_monitor_skips_success_notification_by_default(tmp_path: Path, monkeypatch) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    _healthy_runtime(runtime)
    calls: list[str] = []
    monkeypatch.setattr(urllib.request, "urlopen", lambda *args, **kwargs: calls.append("called"))

    result = run_runtime_health_monitor(
        profile_name="vps_public",
        env={
            "GETINFO_HOME": str(runtime),
            "GETINFO_RUNTIME_PROFILE": "vps_public",
            "FEISHU_WEBHOOK_URL": "https://open.feishu.cn/open-apis/bot/v2/hook/test",
        },
        repo_root=repo,
        timestamp="2026-06-12T01:02:03Z",
    )

    assert result["status"] == "pass"
    assert result["notification"]["status"] == "skipped_pass"
    assert calls == []


def test_runtime_health_monitor_flags_failed_remote_vps_probe(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    _healthy_runtime(runtime)
    probe = runtime / "artifacts" / "deployment" / "remote-vps-probe-20260612T010203Z.json"
    probe.write_text(
        json.dumps(
            {
                "status": "fail",
                "host": "info",
                "profile": "local_dev",
                "returncode": 255,
                "stderrTail": "ssh: connect to host 20.205.235.189 port 22: Operation timed out\n",
            }
        ),
        encoding="utf-8",
    )

    result = run_runtime_health_monitor(
        profile_name="vps_public",
        env={
            "GETINFO_HOME": str(runtime),
            "GETINFO_RUNTIME_PROFILE": "vps_public",
            "GETINFO_REQUIRE_REMOTE_VPS_PROBE": "1",
        },
        repo_root=repo,
        timestamp="2026-06-12T01:02:03Z",
    )

    assert result["status"] == "fail"
    failed = {check["id"]: check for check in result["failedChecks"]}
    assert "health.remote_vps_probe" in failed
    assert "Operation timed out" in failed["health.remote_vps_probe"]["reason"]
