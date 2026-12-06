#!/usr/bin/env python3
"""Local-only SDK/account/config probe. Never emits auth, config bodies or model reasoning."""
from __future__ import annotations

import argparse
import json
import sys
import os
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from getinfo.discovery.codex_policy import assert_safe_config, deny_request, runtime_config


def probe(root: Path) -> dict:
    from pydantic import BaseModel, ConfigDict
    from openai_codex.client import CodexClient, CodexConfig, _resolve_codex_bin
    from openai_codex import __version__

    class Envelope(BaseModel):
        model_config = ConfigDict(extra="allow")

    root.mkdir(parents=True, exist_ok=False, mode=0o700)
    overrides = []
    policy = runtime_config()
    for key, value in policy.items():
        if key == "mcp_servers":
            continue
        if key == "features":
            overrides.extend(f"features.{name}={str(enabled).lower()}" for name, enabled in value.items())
        else:
            overrides.append(key + "=" + ("{}" if isinstance(value, dict) else json.dumps(value)))
    # Empty table overrides merge rather than remove inherited servers. Explicitly
    # disable each configured server, then verify the effective server state.
    home = Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex")))
    inherited = tomllib.loads((home / "config.toml").read_text()).get("mcp_servers", {}) if (home / "config.toml").exists() else {}
    import re
    if any(not re.fullmatch(r"[A-Za-z0-9_-]+", name) for name in inherited):
        raise PermissionError("Unsupported inherited MCP name; explicit isolation required")
    overrides.extend("mcp_servers." + name + ".enabled=false" for name in inherited)
    binary = _resolve_codex_bin(CodexConfig())
    command = [str(binary)]
    for override in overrides:
        command.extend(["-c", override])
    command.extend(["app-server", "--strict-config", "--listen", "stdio://"])
    config = CodexConfig(launch_args_override=tuple(command), cwd=str(root),
                         env={"OPENAI_API_KEY": "", "CODEX_API_KEY": ""})
    receipt = {"sdkVersion": __version__, "status": "blocked", "modelRequests": 0,
               "providerFallback": False, "approvalHandler": "explicit_deny"}
    client = CodexClient(config, approval_handler=deny_request)
    try:
        client.start()
        metadata = client.initialize()
        receipt["runtimeVersion"] = metadata.model_dump(mode="json").get("userAgent")
        wire = client.request("config/read", {"includeLayers": False}, response_model=Envelope).model_dump()
        effective = wire.get("config", {})
        receipt["effectiveSafetyPolicy"] = {
            key: effective.get(key) for key in ("approval_policy", "sandbox_mode", "web_search", "model_provider")}
        receipt["effectiveSafetyPolicy"]["features"] = {
            key: effective.get("features", {}).get(key) for key in policy["features"]}
        receipt["configuredMcpCount"] = len(effective.get("mcp_servers", {}))
        receipt["activeMcpCount"] = sum(s.get("enabled") is not False for s in effective.get("mcp_servers", {}).values())
        # The gate is deliberately strict: omitted/unknown fields do not count as disabled.
        assert_safe_config(effective)
        account = client.account_read().model_dump(mode="json")
        info = account.get("account") or {}
        receipt["accountType"] = info.get("type")
        receipt["authenticated"] = bool(info)
        receipt["status"] = "configuration_pass" if info.get("type") == "chatgpt" else "blocked_auth"
    except Exception as exc:
        import re
        receipt["errorType"] = type(exc).__name__
        if isinstance(exc, PermissionError):
            receipt["reason"] = str(exc)
        diagnostics = "\n".join(client._stderr_lines)
        receipt["unknownFields"] = re.findall(r"unknown (?:field|variant) [`']([^`']+)[`']", diagnostics)
        # SDK stderr can contain auth material; export field names/codes only.
    finally:
        client.close()
    return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = probe(args.root)
    except Exception as exc:
        result = {"status": "blocked", "errorType": type(exc).__name__,
                  "reason": str(exc) if isinstance(exc, PermissionError) else "SDK startup/config probe failed",
                  "modelRequests": 0}
    output = args.root.parent / (args.root.name + "-receipt.json")
    output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    output.chmod(0o600)
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["status"] == "configuration_pass" else 1)
