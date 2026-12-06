from __future__ import annotations

import hashlib
import json
import os
import urllib.request
from pathlib import Path
from typing import Any, Mapping

from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.utils import utc_now, write_json


def _notification_timestamp(timestamp: str | None = None) -> str:
    value = (timestamp or utc_now()).strip()
    return value.replace("-", "").replace(":", "").replace("+00:00", "Z")


def _read_json(path: Path | None) -> dict[str, Any]:
    if path is None:
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def _latest_json(root: Path, pattern: str) -> Path | None:
    if not root.exists():
        return None
    candidates = [path for path in root.glob(pattern) if path.is_file()]
    if not candidates:
        return None
    candidates.sort(key=lambda path: path.stat().st_mtime, reverse=True)
    return candidates[0]


def _redact_secret_like(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            str(key): ("<redacted>" if any(token in str(key).lower() for token in ("key", "token", "secret", "authorization")) else _redact_secret_like(item))
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_redact_secret_like(item) for item in value]
    if isinstance(value, str):
        lowered = value.lower()
        if "bearer " in lowered or "api_key" in lowered or "apikey" in lowered:
            return "<redacted>"
    return value


def _blocker_payload(deployment_dir: Path) -> dict[str, Any]:
    watcher_path = _latest_json(deployment_dir, "ai-provider-activation-watcher-*.json")
    handoff_path = _latest_json(deployment_dir, "ai-provider-handoff-*.json")
    readiness_path = _latest_json(deployment_dir, "ai-provider-readiness-*.json")
    activation_path = _latest_json(deployment_dir, "ai-provider-activation-[0-9]*.json")

    watcher = _read_json(watcher_path)
    handoff = _read_json(handoff_path)
    readiness = _read_json(readiness_path)
    activation = _read_json(activation_path)

    recommended_path = handoff.get("recommendedPath") if isinstance(handoff.get("recommendedPath"), dict) else {}
    provider_waiting_progress = (
        handoff.get("providerWaitingProgress")
        if isinstance(handoff.get("providerWaitingProgress"), dict)
        else {}
    )
    provider_paths = handoff.get("providerPaths") if isinstance(handoff.get("providerPaths"), list) else []
    recommended_provider = str(recommended_path.get("provider") or "")
    recommended_provider_path: dict[str, Any] = {}
    for item in provider_paths:
        if isinstance(item, dict) and str(item.get("id") or "") == recommended_provider:
            recommended_provider_path = item
            break

    blockers: list[str] = []
    for item in handoff.get("blockers") if isinstance(handoff.get("blockers"), list) else []:
        blockers.append(str(item))
    next_action = str(watcher.get("nextAction") or activation.get("nextManualAction") or "")
    if not next_action and blockers:
        next_action = "Complete the recommended AI provider handoff, then let the watcher rerun."

    is_blocked = (
        str(watcher.get("status") or "").lower() in {"blocked", "fail", "failed"}
        or str(watcher.get("action") or "").lower() in {"handoff_blocked", "readiness_failed"}
        or str(handoff.get("status") or "").lower() == "blocked"
        or str(readiness.get("status") or "").lower() == "fail"
    )
    return {
        "blocked": is_blocked,
        "watcherStatus": str(watcher.get("status") or ""),
        "watcherAction": str(watcher.get("action") or ""),
        "handoffStatus": str(handoff.get("status") or ""),
        "readinessStatus": str(readiness.get("status") or ""),
        "activationStatus": str(activation.get("status") or ""),
        "recommendedProvider": recommended_provider,
        "recommendedProviderStatus": str(recommended_provider_path.get("status") or ""),
        "recommendedReason": str(recommended_path.get("reason") or ""),
        "blockers": blockers,
        "setupCommands": [str(item) for item in recommended_provider_path.get("setupCommands", []) if item]
        if isinstance(recommended_provider_path.get("setupCommands"), list)
        else [],
        "verificationCommand": str(recommended_provider_path.get("verificationCommand") or ""),
        "activationCommand": str(recommended_provider_path.get("activationCommand") or ""),
        "nextAction": next_action,
        "providerWaitingProgress": provider_waiting_progress,
        "paths": {
            "watcher": str(watcher_path or ""),
            "handoff": str(handoff_path or ""),
            "readiness": str(readiness_path or ""),
            "activation": str(activation_path or ""),
            "handoffMarkdown": str(handoff.get("markdownPath") or watcher.get("handoffMarkdownPath") or ""),
        },
    }


def _fingerprint(blocker: dict[str, Any]) -> str:
    stable = {
        "watcherStatus": blocker.get("watcherStatus"),
        "watcherAction": blocker.get("watcherAction"),
        "handoffStatus": blocker.get("handoffStatus"),
        "readinessStatus": blocker.get("readinessStatus"),
        "recommendedProvider": blocker.get("recommendedProvider"),
        "recommendedProviderStatus": blocker.get("recommendedProviderStatus"),
        "blockers": blocker.get("blockers"),
        "paths": blocker.get("paths"),
    }
    raw = json.dumps(stable, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _read_state(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def _message_text(blocker: dict[str, Any], *, webui_url: str | None, artifact_path: Path) -> str:
    lines = [
        "GetInformation AI provider blocker needs attention.",
        f"Status: watcher={blocker.get('watcherStatus') or 'unknown'} action={blocker.get('watcherAction') or 'unknown'} readiness={blocker.get('readinessStatus') or 'unknown'}",
        f"Recommended provider: {blocker.get('recommendedProvider') or 'unknown'} ({blocker.get('recommendedProviderStatus') or 'unknown'})",
    ]
    reason = str(blocker.get("recommendedReason") or "")
    if reason:
        lines.append(f"Reason: {reason}")
    blockers = blocker.get("blockers") if isinstance(blocker.get("blockers"), list) else []
    for item in blockers[:5]:
        lines.append(f"- {item}")
    setup = blocker.get("setupCommands") if isinstance(blocker.get("setupCommands"), list) else []
    if setup:
        lines.append("Setup:")
        lines.extend(f"  {command}" for command in setup[:3])
    if blocker.get("verificationCommand"):
        lines.append(f"Verify: {blocker['verificationCommand']}")
    if blocker.get("activationCommand"):
        lines.append(f"Activate: {blocker['activationCommand']}")
    if blocker.get("nextAction"):
        lines.append(f"Next: {blocker['nextAction']}")
    progress = blocker.get("providerWaitingProgress") if isinstance(blocker.get("providerWaitingProgress"), dict) else {}
    if progress:
        lines.append("Provider-waiting progress:")
        lines.append(
            "  expert corpus={expert} idea signatures={ideas} source docs={docs} chunks={chunks} completed tasks={completed} blocked tasks={blocked}".format(
                expert=progress.get("expertCorpusDocumentCount", 0),
                ideas=progress.get("expertIdeaSignatureCount", 0),
                docs=progress.get("sourceDocumentCount", 0),
                chunks=progress.get("documentChunkCount", 0),
                completed=progress.get("completedTaskCount", 0),
                blocked=progress.get("blockedTaskCount", 0),
            )
        )
    lines.append(f"WebUI: {webui_url or 'open through SSH tunnel at http://127.0.0.1:8765'}")
    lines.append(f"Artifact: {artifact_path}")
    return "\n".join(lines)


def _notify_feishu(
    webhook_url: str | None,
    *,
    blocker: dict[str, Any],
    webui_url: str | None,
    artifact_path: Path,
) -> dict[str, Any]:
    if not blocker.get("blocked"):
        return {"status": "skipped_not_blocked"}
    if not webhook_url:
        return {"status": "skipped_no_webhook"}
    body = {
        "msg_type": "text",
        "content": {"text": _message_text(blocker, webui_url=webui_url, artifact_path=artifact_path)},
    }
    request = urllib.request.Request(
        webhook_url,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            response_body = response.read().decode("utf-8", errors="replace")
    except Exception as exc:  # pragma: no cover - network-dependent
        return {"status": "failed", "error_type": type(exc).__name__, "error": str(exc)}
    return {"status": "sent", "response": response_body[:500]}


def _notify_webui_inbox(
    *,
    blocker: dict[str, Any],
    webui_url: str | None,
    artifact_path: Path,
) -> dict[str, Any]:
    if not blocker.get("blocked"):
        return {"status": "skipped_not_blocked", "channel": "webui_inbox"}
    return {
        "status": "sent",
        "channel": "webui_inbox",
        "delivery": "local_artifact",
        "message": _message_text(blocker, webui_url=webui_url, artifact_path=artifact_path),
    }


def notify_provider_blocker(
    *,
    profile_name: str | None = None,
    env: Mapping[str, str] | None = None,
    repo_root: str | Path | None = None,
    webhook_url: str | None = None,
    webui_url: str | None = None,
    timestamp: str | None = None,
    force_notify: bool = False,
) -> dict[str, Any]:
    profile = resolve_runtime_profile(profile_name=profile_name, env=env, repo_root=repo_root)
    stamp = _notification_timestamp(timestamp)
    notifications_root = profile.paths["home"] / "artifacts" / "notifications"
    artifact_path = notifications_root / f"provider-blocker-{stamp}.json"
    state_path = notifications_root / "provider-blocker-notifier-state.json"
    deployment_dir = profile.paths["home"] / "artifacts" / "deployment"
    blocker = _blocker_payload(deployment_dir)
    blocker = _redact_secret_like(blocker)
    source_env = env or os.environ
    resolved_webhook = webhook_url or source_env.get("FEISHU_WEBHOOK_URL")
    resolved_webui_url = webui_url or source_env.get("GETINFO_WEBUI_PUBLIC_URL") or source_env.get("GETINFO_WEBUI_URL")
    notify_channel = str(source_env.get("GETINFO_PROVIDER_BLOCKER_NOTIFY_CHANNEL") or "").strip().lower()
    blocker_fingerprint = _fingerprint(blocker)
    state = _read_state(state_path)

    if not blocker.get("blocked"):
        notification = {"status": "skipped_not_blocked", "state_path": str(state_path)}
        status = "not_blocked"
    elif not force_notify and state.get("last_blocker_fingerprint") == blocker_fingerprint:
        notification = {
            "status": "skipped_duplicate",
            "state_path": str(state_path),
            "last_notified_at": state.get("last_notified_at", ""),
        }
        status = "blocked"
    else:
        if notify_channel in {"webui", "webui_inbox", "local_artifact"}:
            notification = _notify_webui_inbox(
                blocker=blocker,
                webui_url=resolved_webui_url,
                artifact_path=artifact_path,
            )
        else:
            notification = _notify_feishu(
                resolved_webhook,
                blocker=blocker,
                webui_url=resolved_webui_url,
                artifact_path=artifact_path,
            )
        status = "blocked"

    if blocker.get("blocked") and notification.get("status") == "sent":
        write_json(
            state_path,
            {
                "last_blocker_fingerprint": blocker_fingerprint,
                "last_notified_at": stamp,
                "last_notification_artifact": str(artifact_path),
                "last_recommended_provider": blocker.get("recommendedProvider"),
            },
        )
    result = {
        "status": status,
        "profile": profile.name,
        "timestamp": stamp,
        "artifact_path": str(artifact_path),
        "state_path": str(state_path),
        "blockerFingerprint": blocker_fingerprint,
        "blocker": blocker,
        "notification": notification,
    }
    write_json(artifact_path, result)
    return result
