from __future__ import annotations

import json
import urllib.request
from pathlib import Path

from getinfo.runtime.provider_blocker_notifier import notify_provider_blocker


def _write_blocked_provider_artifacts(runtime: Path) -> None:
    deployment = runtime / "artifacts" / "deployment"
    deployment.mkdir(parents=True)
    (deployment / "ai-provider-readiness-20260617T010000Z.json").write_text(
        json.dumps({"status": "fail", "profile": "vps_public"}, ensure_ascii=False),
        encoding="utf-8",
    )
    (deployment / "ai-provider-handoff-20260617T010100Z.json").write_text(
        json.dumps(
            {
                "status": "blocked",
                "profile": "vps_public",
                "readinessStatus": "fail",
                "recommendedPath": {
                    "provider": "vertex_gemini",
                    "reason": "ADC login is missing but project configuration is present.",
                },
                "blockers": [
                    "No high-reasoning provider is currently selectable.",
                    "Vertex application-default credentials are missing.",
                ],
                "providerWaitingProgress": {
                    "expertCorpusDocumentCount": 65,
                    "expertIdeaSignatureCount": 40,
                    "sourceDocumentCount": 7838,
                    "documentChunkCount": 7952,
                    "completedTaskCount": 16,
                    "blockedTaskCount": 1,
                },
                "providerPaths": [
                    {
                        "id": "vertex_gemini",
                        "status": "needs_adc_login",
                        "setupCommands": ["ssh info 'gcloud auth application-default login --no-launch-browser'"],
                        "verificationCommand": "ssh info 'gcloud auth application-default print-access-token >/dev/null'",
                        "activationCommand": "ssh info 'cd /opt/getinformation/repo && sudo GETINFO_HOME=/opt/getinformation .venv/bin/python scripts/activate_ai_provider_after_auth.py --profile vps_public --execute'",
                    }
                ],
                "markdownPath": "/opt/getinformation/artifacts/deployment/ai-provider-handoff.md",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (deployment / "ai-provider-activation-watcher-20260617T010200Z.json").write_text(
        json.dumps(
            {
                "status": "blocked",
                "profile": "vps_public",
                "action": "handoff_blocked",
                "readinessStatus": "fail",
                "handoffStatus": "blocked",
                "nextAction": "Complete the recommended AI-provider handoff.",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


def test_provider_blocker_notifier_writes_webui_inbox_artifact(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    _write_blocked_provider_artifacts(runtime)

    result = notify_provider_blocker(
        profile_name="vps_public",
        env={
            "GETINFO_HOME": str(runtime),
            "GETINFO_RUNTIME_PROFILE": "vps_public",
            "GETINFO_PROVIDER_BLOCKER_NOTIFY_CHANNEL": "webui_inbox",
            "GETINFO_WEBUI_URL": "http://127.0.0.1:8765",
        },
        repo_root=repo,
        timestamp="2026-06-17T02:03:04Z",
    )

    assert result["status"] == "blocked"
    assert result["blocker"]["recommendedProvider"] == "vertex_gemini"
    assert result["blocker"]["recommendedProviderStatus"] == "needs_adc_login"
    assert result["notification"]["status"] == "sent"
    assert result["notification"]["channel"] == "webui_inbox"
    assert "gcloud auth application-default login" in result["notification"]["message"]
    assert "expert corpus=65" in result["notification"]["message"]
    assert result["blocker"]["providerWaitingProgress"]["documentChunkCount"] == 7952
    assert "http://127.0.0.1:8765" in result["notification"]["message"]
    artifact = Path(result["artifact_path"])
    assert artifact == runtime / "artifacts" / "notifications" / "provider-blocker-20260617T020304Z.json"
    saved = json.loads(artifact.read_text(encoding="utf-8"))
    assert saved["blocker"]["paths"]["handoff"].endswith("ai-provider-handoff-20260617T010100Z.json")


def test_provider_blocker_notifier_sends_feishu_without_secret_content(tmp_path: Path, monkeypatch) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    _write_blocked_provider_artifacts(runtime)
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

    result = notify_provider_blocker(
        profile_name="vps_public",
        env={
            "GETINFO_HOME": str(runtime),
            "GETINFO_RUNTIME_PROFILE": "vps_public",
            "FEISHU_WEBHOOK_URL": "https://open.feishu.cn/open-apis/bot/v2/hook/provider",
        },
        repo_root=repo,
        timestamp="2026-06-17T02:03:04Z",
    )

    assert result["notification"]["status"] == "sent"
    assert calls
    text = calls[0]["body"]["content"]["text"]
    assert "GetInformation AI provider blocker needs attention" in text
    assert "vertex_gemini" in text
    assert "source docs=7838" in text
    assert "sk-" not in text
    assert "Bearer " not in text
    assert (runtime / "artifacts" / "notifications" / "provider-blocker-notifier-state.json").exists()


def test_provider_blocker_notifier_dedupes_same_blocker(tmp_path: Path, monkeypatch) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    _write_blocked_provider_artifacts(runtime)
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

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    env = {
        "GETINFO_HOME": str(runtime),
        "GETINFO_RUNTIME_PROFILE": "vps_public",
        "FEISHU_WEBHOOK_URL": "https://open.feishu.cn/open-apis/bot/v2/hook/provider",
    }

    first = notify_provider_blocker(profile_name="vps_public", env=env, repo_root=repo, timestamp="2026-06-17T02:03:04Z")
    second = notify_provider_blocker(profile_name="vps_public", env=env, repo_root=repo, timestamp="2026-06-17T03:03:04Z")

    assert first["notification"]["status"] == "sent"
    assert second["notification"]["status"] == "skipped_duplicate"
    assert len(calls) == 1
    assert Path(second["artifact_path"]).exists()


def test_provider_blocker_notifier_skips_when_readiness_passes(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    deployment = runtime / "artifacts" / "deployment"
    deployment.mkdir(parents=True)
    (deployment / "ai-provider-readiness-20260617T010000Z.json").write_text(
        json.dumps({"status": "pass", "profile": "vps_public"}, ensure_ascii=False),
        encoding="utf-8",
    )
    (deployment / "ai-provider-activation-watcher-20260617T010200Z.json").write_text(
        json.dumps({"status": "pass", "action": "already_active", "readinessStatus": "pass"}, ensure_ascii=False),
        encoding="utf-8",
    )

    result = notify_provider_blocker(
        profile_name="vps_public",
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "vps_public"},
        repo_root=repo,
        timestamp="2026-06-17T02:03:04Z",
    )

    assert result["status"] == "not_blocked"
    assert result["notification"]["status"] == "skipped_not_blocked"
    assert Path(result["artifact_path"]).exists()
