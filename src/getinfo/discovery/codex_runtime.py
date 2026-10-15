"""Optional official SDK worker. The web/backend environment never imports the SDK."""
from __future__ import annotations

import json
import os
import re
import threading
import tomllib
from pathlib import Path

from getinfo.discovery.codex_policy import ContinuationRejected, assert_safe_config, deny_request, runtime_config
from getinfo.application.permissions import digest


def public_event(method: str, payload: dict) -> dict | None:
    if method == "thread/tokenUsage/updated":
        values = payload.get("tokenUsage", {}).get("total") or {}
        counts = {key: value for key, value in values.items() if key in {
            "inputTokens", "cachedInputTokens", "outputTokens", "reasoningOutputTokens", "totalTokens"}
            and type(value) is int and value >= 0}
        return {"type": "usage", "scope": "native_thread_cumulative", "reported": counts, "costUsd": None}
    if method == "turn/completed" and payload.get("turn", {}).get("status") == "failed":
        error = payload["turn"].get("error") or {}
        try:
            code = json.loads(error.get("message", "")).get("error", {}).get("code")
        except (TypeError, ValueError):
            code = None
        allowed = {"invalid_json_schema", "model_not_found", "rate_limit_exceeded",
                   "insufficient_quota", "invalid_api_key", "authentication_error"}
        return {"type": "runtime_failure", "code": code if code in allowed else "provider_error"}
    if method not in {"item/started", "item/completed"}:
        return None
    item = payload.get("item", {})
    kind = item.get("type")
    if kind in {"reasoning", "agentMessage", "userMessage", "contextCompaction", "plan"}:
        return None
    if kind not in {"mcpToolCall", "webSearch"}:
        raise PermissionError("Unexpected native tool denied")
    if kind == "mcpToolCall" and item.get("server") != "getinformation":
        raise PermissionError("Unexpected MCP server denied")
    return {"type": kind, "tool": item.get("tool", "web_search"),
            "phase": method.split("/")[-1]}


def _overrides(policy: dict) -> list[str]:
    result = []
    for key, value in policy.items():
        if key in {"features", "mcp_servers"}:
            continue
        result.append(key + "=" + json.dumps(value))
    result += [f"features.{key}={str(value).lower()}" for key, value in policy["features"].items()]
    home = Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex")))
    inherited = tomllib.loads((home / "config.toml").read_text()).get("mcp_servers", {}) if (home / "config.toml").exists() else {}
    if "getinformation" in inherited or any(not re.fullmatch(r"[A-Za-z0-9_-]+", name) for name in inherited):
        raise PermissionError("Inherited MCP names require explicit isolation")
    result += [f"mcp_servers.{name}.enabled=false" for name in inherited]
    def emit(prefix, value):
        if isinstance(value, dict):
            for key, child in value.items():
                emit(prefix + "." + key, child)
        else:
            result.append(prefix + "=" + json.dumps(value))
    for name, server in policy["mcp_servers"].items():
        emit("mcp_servers." + name, server)
    result += ["notify=[]", "include_apps_instructions=false", "show_raw_agent_reasoning=false",
               "project_doc_max_bytes=0", "analytics.enabled=false"]
    return result


def check_catalog(payload: dict, expected: dict) -> dict:
    counts = {}
    servers = {s["name"]: s for s in payload.get("data", [])}
    for name, config in expected.items():
        server = servers.get(name) or {}
        tools = server.get("tools") or {}
        if server.get("toolsError") or set(tools) != set(config["enabled_tools"]):
            raise PermissionError("Required application tool catalog is unavailable or mismatched")
        counts[name] = len(tools)
    return counts


def check_thread(payload: dict) -> None:
    if (payload.get("model") != "gpt-6.1-sol" or payload.get("modelProvider") != "openai"
            or payload.get("approvalPolicy") != "never" or payload.get("sandbox", {}).get("type") != "readOnly"):
        raise PermissionError("Runtime thread did not acknowledge the required model/provider/permission policy")


def check_resumable_thread(thread: dict, expected_id: str) -> None:
    path = Path(thread["path"]) if thread.get("path") else None
    if (thread.get("id") != expected_id or thread.get("modelProvider") != "openai"
            or thread.get("ephemeral") is not False or path is None
            or "archived_sessions" in path.parts or "sessions" not in path.parts
            or thread.get("status", {}).get("type") not in {"notLoaded", "idle"}):
        raise ContinuationRejected("Native session is archived, active, missing or incompatible; no automatic unarchive/fallback")


def check_run_binding(payload: dict, run_id: str) -> None:
    try:
        texts = [json.loads(c["text"]) for c in payload.get("content", []) if c.get("type") == "text"]
        bound = not payload.get("isError") and len(texts) == 1 and texts[0]["result"]["runId"] == run_id
    except (ValueError, KeyError, TypeError):
        bound = False
    if not bound:
        raise PermissionError("MCP context is not bound to this investigation run")


def history_checkpoint(turns: list[dict]) -> str:
    ids = [turn.get("id") for turn in turns]
    if (len(turns) > 200 or any(not isinstance(id_, str) or not id_ for id_ in ids)
            or len(set(ids)) != len(ids)
            or any(t.get("status") not in {"completed", "interrupted", "failed"} for t in turns)):
        raise ContinuationRejected("Native history is active, invalid or exceeds the bounded checkpoint window")
    return digest([{"id": t["id"], "status": t["status"]} for t in turns])


class ControlledCodex:
    def __init__(self, execution_root: Path, *, mcp: dict | None = None):
        from openai_codex.client import CodexClient, CodexConfig, _resolve_codex_bin
        from pydantic import BaseModel, ConfigDict

        class Envelope(BaseModel):
            model_config = ConfigDict(extra="allow")

        execution_root = Path(execution_root).resolve()
        if any((p / ".git").exists() or (p / ".codex/config.toml").exists()
               for p in (execution_root, *execution_root.parents) if p != Path.home()):
            raise PermissionError("SDK execution directory must be outside repository/config ancestry")
        execution_root.mkdir(parents=True, exist_ok=False, mode=0o700)
        policy = runtime_config()
        policy["mcp_servers"] = mcp or {}
        assert_safe_config(policy, expected_mcp=mcp)
        binary = _resolve_codex_bin(CodexConfig())
        command = [str(binary)]
        for override in _overrides(policy):
            command += ["-c", override]
        command += ["app-server", "--strict-config", "--listen", "stdio://"]
        config = CodexConfig(launch_args_override=tuple(command), cwd=str(execution_root),
                             env={"OPENAI_API_KEY": "", "CODEX_API_KEY": ""})
        self.client = CodexClient(config, approval_handler=deny_request)
        try:
            self.client.start()
            self.metadata = self.client.initialize().model_dump(mode="json")
            effective = self.client.request("config/read", {"includeLayers": False},
                                            response_model=Envelope).model_dump()["config"]
            assert_safe_config(effective, expected_mcp=mcp)
            if effective.get("notify") or effective.get("hooks"):
                raise PermissionError("Inherited hooks/notifications require explicit isolation")
            account = self.client.account_read().model_dump(mode="json").get("account") or {}
            if account.get("type") != "chatgpt":
                raise PermissionError("Existing ChatGPT login required; no API-key/provider fallback")
            self.account_scope = digest({"email": account["email"], "type": "chatgpt"}) if account.get("email") else None
        except Exception:
            self.client.close()
            raise
        self.root = execution_root
        self.expected_mcp = mcp or {}

    def close(self):
        self.client.close()

    def history_checkpoint(self, thread_id):
        from openai_codex.generated.v2_all import ThreadTurnsListResponse
        turns, cursor = [], None
        for _ in range(2):
            page = self.client.request("thread/turns/list", {
                "threadId": thread_id, "itemsView": "notLoaded", "limit": 100,
                "sortDirection": "asc", **({"cursor": cursor} if cursor else {})},
                response_model=ThreadTurnsListResponse).model_dump(mode="json", by_alias=True)
            turns.extend(page["data"])
            cursor = page.get("nextCursor")
            if not cursor:
                return history_checkpoint(turns)
        raise ContinuationRejected("Native history exceeds the bounded checkpoint window")

    def run(self, question: str, *, instructions: str, on_event=lambda event: None,
            cancel=None, timeout=1200, thread_id=None, output_schema=None, expected_run_id=None,
            expected_checkpoint=None):
        from openai_codex import Thread
        from openai_codex.generated.v2_all import ReasoningEffort

        params = {"approvalPolicy": "never", "sandbox": "read-only", "model": "gpt-6.1-sol",
                  "modelProvider": "openai", "baseInstructions": instructions, "cwd": str(self.root)}
        if thread_id:
            stored = self.client.thread_read(thread_id).thread.model_dump(mode="json", by_alias=True)
            check_resumable_thread(stored, thread_id)
            if not expected_checkpoint or self.history_checkpoint(thread_id) != expected_checkpoint:
                raise ContinuationRejected("Native history changed outside the selected research run; resume rejected")
            params["excludeTurns"] = True
            # Do not inherit the previous run's MCP root, run ID or tool approvals.
            params["config"] = {**runtime_config(), "mcp_servers": self.expected_mcp}
            started = self.client.thread_resume(thread_id, params)
        else:
            started = self.client.thread_start(params)
        check_thread(started.model_dump(mode="json", by_alias=True))
        if thread_id and started.thread.id != thread_id:
            raise PermissionError("Resume returned a different native session")
        resumed = bool(thread_id)
        thread_id = started.thread.id
        if self.expected_mcp:
            from openai_codex.generated.v2_all import ListMcpServerStatusResponse
            catalog = self.client.request("mcpServerStatus/list", {"threadId": thread_id},
                                          response_model=ListMcpServerStatusResponse).model_dump(mode="json", by_alias=True)
            counts = check_catalog(catalog, self.expected_mcp)
            on_event({"type": "tool_catalog", "servers": counts})
            if expected_run_id is None:
                raise PermissionError("Run-scoped MCP context required")
            from openai_codex.generated.v2_all import McpServerToolCallResponse
            context = self.client.request("mcpServer/tool/call", {
                "threadId": thread_id, "server": "getinformation",
                "tool": "get_investigation_context", "arguments": {}},
                response_model=McpServerToolCallResponse).model_dump(mode="json", by_alias=True)
            check_run_binding(context, expected_run_id)
            on_event({"type": "run_binding", "runId": expected_run_id, "verified": True})
        if resumed and self.history_checkpoint(thread_id) != expected_checkpoint:
            raise ContinuationRejected("Native history changed while loading the selected session; turn rejected")
        on_event({"type": "thread", "threadId": thread_id, "model": "gpt-6.1-sol", "effort": "xhigh",
                  "resumed": resumed})
        handle = Thread(self.client, thread_id).turn(question, effort=ReasoningEffort.xhigh,
                                                    output_schema=output_schema)
        stopped = threading.Event()
        expired = threading.Event()

        def watch():
            import time
            deadline = time.monotonic() + timeout
            while not stopped.wait(0.2):
                if (cancel and cancel()) or time.monotonic() >= deadline:
                    expired.set()
                    try:
                        handle.interrupt()
                    except Exception:
                        pass
                    return

        watcher = threading.Thread(target=watch, daemon=True)
        watcher.start()
        answer, usage, completed = "", None, False
        try:
            for notification in handle.stream():
                payload = notification.payload.model_dump(mode="json", by_alias=True)
                event = public_event(notification.method, payload)
                if event:
                    on_event(event)
                if notification.method == "item/completed" and payload.get("item", {}).get("type") == "agentMessage":
                    answer = payload["item"].get("text", "")
                if notification.method == "thread/tokenUsage/updated":
                    usage = payload.get("tokenUsage", {}).get("total")
                if notification.method == "turn/completed":
                    state = payload.get("turn", {}).get("status")
                    completed = state == "completed"
            checkpoint = self.history_checkpoint(thread_id)
            on_event({"type": "native_checkpoint", "threadId": thread_id, "checkpoint": checkpoint})
            if expired.is_set():
                raise InterruptedError("Investigation cancelled or deadline reached")
            if not completed or not answer:
                raise RuntimeError("Codex turn did not complete with a final answer")
            return {"threadId": thread_id, "text": answer, "usage": usage, "costUsd": None,
                    "model": "gpt-6.1-sol", "provider": "openai", "effortRequested": "xhigh"}
        except Exception:
            try:
                handle.interrupt()
            except Exception:
                pass
            raise
        finally:
            stopped.set()
            watcher.join(timeout=1)
