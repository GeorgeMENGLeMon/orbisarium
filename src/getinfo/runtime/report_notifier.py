from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import urllib.request
from pathlib import Path
from typing import Any, Mapping

from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.utils import utc_now, write_json


def _notification_timestamp(timestamp: str | None = None) -> str:
    value = (timestamp or utc_now()).strip()
    return value.replace("-", "").replace(":", "").replace("+00:00", "Z")


def _discover_latest_report(reports_root: Path) -> Path | None:
    if not reports_root.exists():
        return None
    reports = [path for path in reports_root.rglob("*.md") if path.is_file()]
    if not reports:
        return None
    return max(reports, key=lambda path: path.stat().st_mtime)


def _read_title(path: Path) -> str:
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            text = line.strip()
            if not text:
                continue
            match = re.match(r"^#\s+(.+)$", text)
            if match:
                return match.group(1).strip()
            return text[:120]
    except Exception:
        pass
    return path.stem


def _report_payload(path: Path, *, reports_root: Path) -> dict[str, Any]:
    try:
        rel = str(path.relative_to(reports_root))
    except ValueError:
        rel = path.name
    return {
        "title": _read_title(path),
        "name": path.name,
        "path": str(path),
        "relative_path": rel,
        "size_bytes": path.stat().st_size,
        "mtime_ns": path.stat().st_mtime_ns,
    }


def _report_fingerprint(report: dict[str, Any]) -> str:
    return f"{report['path']}::{report['mtime_ns']}::{report['size_bytes']}"


def _read_state(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _feishu_text(report: dict[str, Any], *, webui_url: str | None, artifact_path: Path) -> str:
    lines = [
        "GetInformation report ready.",
        f"Title: {report['title']}",
        f"File: {report['relative_path']}",
        f"Path: {report['path']}",
    ]
    if webui_url:
        lines.append(f"WebUI: {webui_url}")
    else:
        lines.append("WebUI: open through SSH tunnel at http://127.0.0.1:8765")
    lines.append(f"Notification artifact: {artifact_path}")
    return "\n".join(lines)


def _notify_feishu(
    webhook_url: str | None,
    *,
    report: dict[str, Any] | None,
    webui_url: str | None,
    artifact_path: Path,
) -> dict[str, Any]:
    if report is None:
        return {"status": "skipped_no_report"}
    if not webhook_url:
        return {"status": "skipped_no_webhook"}
    body = {
        "msg_type": "text",
        "content": {
            "text": _feishu_text(report, webui_url=webui_url, artifact_path=artifact_path),
        },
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
    except Exception as exc:  # pragma: no cover - network shape is environment-dependent
        return {"status": "failed", "error_type": type(exc).__name__, "error": str(exc)}
    return {"status": "sent", "response": response_body[:500]}


def _applescript_string(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _notify_macos(
    *,
    report: dict[str, Any] | None,
    webui_url: str | None,
    artifact_path: Path,
) -> dict[str, Any]:
    if report is None:
        return {"status": "skipped_no_report", "channel": "macos"}
    if platform.system() != "Darwin":
        return {"status": "skipped_unsupported_platform", "channel": "macos", "platform": platform.system()}
    if shutil.which("osascript") is None:
        return {"status": "skipped_missing_osascript", "channel": "macos"}
    body = _feishu_text(report, webui_url=webui_url, artifact_path=artifact_path)
    script = (
        "display notification "
        f"{_applescript_string(body[:240])} "
        "with title "
        f"{_applescript_string('GetInformation report ready')} "
        "subtitle "
        f"{_applescript_string(report['title'][:80])}"
    )
    try:
        subprocess.run(["osascript", "-e", script], check=True, text=True, capture_output=True)
    except Exception as exc:  # pragma: no cover - depends on local macOS notification permissions
        return {"status": "failed", "channel": "macos", "error_type": type(exc).__name__, "error": str(exc)}
    return {"status": "sent", "channel": "macos"}


def _notify_webui_inbox(
    *,
    report: dict[str, Any] | None,
    webui_url: str | None,
    artifact_path: Path,
) -> dict[str, Any]:
    if report is None:
        return {"status": "skipped_no_report", "channel": "webui_inbox"}
    return {
        "status": "sent",
        "channel": "webui_inbox",
        "delivery": "local_artifact",
        "message": _feishu_text(report, webui_url=webui_url, artifact_path=artifact_path),
    }


def notify_latest_report(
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
    artifact_path = notifications_root / f"report-{stamp}.json"
    state_path = notifications_root / "report-notifier-state.json"
    latest_report = _discover_latest_report(profile.paths["reports"])
    report = _report_payload(latest_report, reports_root=profile.paths["reports"]) if latest_report else None
    source_env = env or os.environ
    resolved_webhook = webhook_url or source_env.get("FEISHU_WEBHOOK_URL")
    resolved_webui_url = webui_url or source_env.get("GETINFO_WEBUI_PUBLIC_URL") or source_env.get("GETINFO_WEBUI_URL")
    notify_channel = str(source_env.get("GETINFO_REPORT_NOTIFY_CHANNEL") or "").strip().lower()
    state = _read_state(state_path)
    if report is not None and not force_notify and state.get("last_report_fingerprint") == _report_fingerprint(report):
        notification = {
            "status": "skipped_duplicate",
            "state_path": str(state_path),
            "last_notified_at": state.get("last_notified_at", ""),
        }
    else:
        if notify_channel == "macos":
            notification = _notify_macos(report=report, webui_url=resolved_webui_url, artifact_path=artifact_path)
        elif notify_channel in {"webui", "webui_inbox", "local_artifact"}:
            notification = _notify_webui_inbox(
                report=report,
                webui_url=resolved_webui_url,
                artifact_path=artifact_path,
            )
        else:
            notification = _notify_feishu(
                resolved_webhook,
                report=report,
                webui_url=resolved_webui_url,
                artifact_path=artifact_path,
            )
    if report is not None and notification.get("status") == "sent":
        write_json(
            state_path,
            {
                "last_report_fingerprint": _report_fingerprint(report),
                "last_report_path": report["path"],
                "last_notified_at": stamp,
                "last_notification_artifact": str(artifact_path),
            },
        )
    result = {
        "status": "ready" if report is not None else "no_report",
        "profile": profile.name,
        "timestamp": stamp,
        "artifact_path": str(artifact_path),
        "state_path": str(state_path),
        "report": report,
        "notification": notification,
    }
    write_json(artifact_path, result)
    return result
