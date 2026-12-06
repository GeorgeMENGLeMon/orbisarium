from __future__ import annotations

import json
import subprocess
import urllib.request
from pathlib import Path

from getinfo.runtime.report_notifier import notify_latest_report


def test_report_notifier_writes_artifact_without_webhook(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    report_dir = runtime / "artifacts" / "reports" / "2026-06-12"
    report_dir.mkdir(parents=True)
    report = report_dir / "ai-daily-brief.obsidian-private.zh.md"
    report.write_text("# AI Daily Brief — 2026-06-12\n\n## Flash Layer\n\n今日重点。\n", encoding="utf-8")

    result = notify_latest_report(
        profile_name="vps_public",
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "vps_public"},
        repo_root=repo,
        timestamp="2026-06-12T02:03:04Z",
    )

    artifact = Path(result["artifact_path"])
    saved = json.loads(artifact.read_text(encoding="utf-8"))
    assert result["status"] == "ready"
    assert result["report"]["title"] == "AI Daily Brief — 2026-06-12"
    assert result["notification"]["status"] == "skipped_no_webhook"
    assert artifact == runtime / "artifacts" / "notifications" / "report-20260612T020304Z.json"
    assert saved["report"]["path"].endswith("ai-daily-brief.obsidian-private.zh.md")


def test_report_notifier_sends_feishu_message_with_report_pointer(tmp_path: Path, monkeypatch) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    report_dir = runtime / "artifacts" / "reports" / "2026-06-12"
    report_dir.mkdir(parents=True)
    report = report_dir / "research-brief.md"
    report.write_text("# Research Brief — World Models\n\nDeep research payload.\n", encoding="utf-8")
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

    result = notify_latest_report(
        profile_name="vps_public",
        env={
            "GETINFO_HOME": str(runtime),
            "GETINFO_RUNTIME_PROFILE": "vps_public",
            "FEISHU_WEBHOOK_URL": "https://open.feishu.cn/open-apis/bot/v2/hook/report",
            "GETINFO_WEBUI_PUBLIC_URL": "https://getinfo.example.test",
        },
        repo_root=repo,
        timestamp="2026-06-12T02:03:04Z",
    )

    assert result["notification"]["status"] == "sent"
    assert calls
    body = calls[0]["body"]
    assert body["msg_type"] == "text"
    text = body["content"]["text"]
    assert "GetInformation report ready" in text
    assert "Research Brief — World Models" in text
    assert "https://getinfo.example.test" in text
    assert "research-brief.md" in text
    assert "Deep research payload" not in text


def test_report_notifier_sends_macos_notification_without_webhook(tmp_path: Path, monkeypatch) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    report_dir = runtime / "artifacts" / "reports" / "2026-06-12"
    report_dir.mkdir(parents=True)
    report = report_dir / "ai-daily-brief.obsidian-private.zh.md"
    report.write_text("# AI Daily Brief — 2026-06-12\n\nLocal push payload.\n", encoding="utf-8")
    calls: list[list[str]] = []

    monkeypatch.setattr("getinfo.runtime.report_notifier.platform.system", lambda: "Darwin")
    monkeypatch.setattr("getinfo.runtime.report_notifier.shutil.which", lambda name: "/usr/bin/osascript" if name == "osascript" else None)

    def fake_run(cmd, check=False, text=False, capture_output=False):  # type: ignore[no-untyped-def]
        calls.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)

    result = notify_latest_report(
        profile_name="local_dev",
        env={
            "GETINFO_HOME": str(runtime),
            "GETINFO_RUNTIME_PROFILE": "local_dev",
            "GETINFO_REPORT_NOTIFY_CHANNEL": "macos",
        },
        repo_root=repo,
        timestamp="2026-06-12T02:03:04Z",
    )

    assert result["notification"]["status"] == "sent"
    assert result["notification"]["channel"] == "macos"
    assert calls
    assert calls[0][0] == "osascript"
    assert "display notification" in calls[0][2]
    assert "AI Daily Brief" in calls[0][2]
    assert (runtime / "artifacts" / "notifications" / "report-notifier-state.json").exists()


def test_report_notifier_sends_webui_inbox_pointer_without_external_webhook(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    report_dir = runtime / "artifacts" / "reports" / "2026-06-12"
    report_dir.mkdir(parents=True)
    report = report_dir / "ai-daily-brief.obsidian-private.zh.md"
    report.write_text("# AI Daily Brief — 2026-06-12\n\nInbox payload.\n", encoding="utf-8")

    result = notify_latest_report(
        profile_name="vps_public",
        env={
            "GETINFO_HOME": str(runtime),
            "GETINFO_RUNTIME_PROFILE": "vps_public",
            "GETINFO_REPORT_NOTIFY_CHANNEL": "webui_inbox",
            "GETINFO_WEBUI_URL": "http://127.0.0.1:8765",
        },
        repo_root=repo,
        timestamp="2026-06-12T02:03:04Z",
    )

    assert result["notification"]["status"] == "sent"
    assert result["notification"]["channel"] == "webui_inbox"
    assert result["notification"]["delivery"] == "local_artifact"
    assert "AI Daily Brief — 2026-06-12" in result["notification"]["message"]
    assert "http://127.0.0.1:8765" in result["notification"]["message"]
    state_path = runtime / "artifacts" / "notifications" / "report-notifier-state.json"
    assert state_path.exists()
    state = json.loads(state_path.read_text(encoding="utf-8"))
    assert state["last_report_path"].endswith("ai-daily-brief.obsidian-private.zh.md")


def test_report_notifier_dedupes_same_report_delivery(tmp_path: Path, monkeypatch) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    report_dir = runtime / "artifacts" / "reports" / "2026-06-12"
    report_dir.mkdir(parents=True)
    report = report_dir / "ai-daily-brief.obsidian-private.zh.md"
    report.write_text("# AI Daily Brief — 2026-06-12\n\nSame payload.\n", encoding="utf-8")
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
        "FEISHU_WEBHOOK_URL": "https://open.feishu.cn/open-apis/bot/v2/hook/report",
    }
    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    first = notify_latest_report(profile_name="vps_public", env=env, repo_root=repo, timestamp="2026-06-12T02:03:04Z")
    second = notify_latest_report(profile_name="vps_public", env=env, repo_root=repo, timestamp="2026-06-12T02:04:04Z")

    assert first["notification"]["status"] == "sent"
    assert second["notification"]["status"] == "skipped_duplicate"
    assert len(calls) == 1
    assert (runtime / "artifacts" / "notifications" / "report-notifier-state.json").exists()
    assert Path(second["artifact_path"]).exists()


def test_report_notifier_records_no_report_without_sending(tmp_path: Path, monkeypatch) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    calls: list[str] = []
    monkeypatch.setattr(urllib.request, "urlopen", lambda *args, **kwargs: calls.append("called"))

    result = notify_latest_report(
        profile_name="vps_public",
        env={
            "GETINFO_HOME": str(runtime),
            "GETINFO_RUNTIME_PROFILE": "vps_public",
            "FEISHU_WEBHOOK_URL": "https://open.feishu.cn/open-apis/bot/v2/hook/report",
        },
        repo_root=repo,
        timestamp="2026-06-12T02:03:04Z",
    )

    assert result["status"] == "no_report"
    assert result["notification"]["status"] == "skipped_no_report"
    assert calls == []
    assert Path(result["artifact_path"]).exists()
