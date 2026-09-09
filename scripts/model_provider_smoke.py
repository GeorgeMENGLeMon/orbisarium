#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import struct
import sys
import zlib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from getinfo.harness.capabilities import (
    ModelRequest,
    RoutingPolicy,
)
from getinfo.harness.drivers import ModelRegistry, load_capability_route
from getinfo.harness.smoke import run_model_provider_smoke
from getinfo.runtime.env import read_runtime_env_files
from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.utils import load_data, new_run_id


AGENT_ALIASES = {
    "critic": "agent_output_quality_critic",
    "orchestrator": "critic_orchestrator_agent",
    "synthesis": "final_synthesis_critic",
}


def _png_chunk(kind: bytes, payload: bytes) -> bytes:
    return (
        struct.pack(">I", len(payload))
        + kind
        + payload
        + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)
    )


def _solid_rgb_png(red: int, green: int, blue: int, *, size: int = 8) -> bytes:
    header = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)
    scanline = b"\x00" + bytes((red, green, blue)) * size
    pixels = zlib.compress(scanline * size)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", header)
        + _png_chunk(b"IDAT", pixels)
        + _png_chunk(b"IEND", b"")
    )


def _build_synthetic_probe(
    fixture_root: Path,
    *,
    route_id: str,
    requires_vision_input: bool,
) -> dict[str, Any]:
    fixture_root.mkdir(parents=True, exist_ok=True)
    marker = "GETINFO_SMOKE_" + secrets.token_hex(16)
    context_path = fixture_root / "context.txt"
    context_bytes = (marker + "\n").encode("utf-8")
    context_path.write_bytes(context_bytes)
    context_sha256 = hashlib.sha256(context_bytes).hexdigest()
    image_paths: tuple[str, ...] = ()
    if requires_vision_input:
        image_path = fixture_root / "pixel.png"
        image_path.write_bytes(_solid_rgb_png(255, 0, 255))
        image_paths = (str(image_path),)

    output_schema: dict[str, Any] = {
        "type": "object",
        "required": ["status"],
        "properties": {"status": {"type": "string", "const": "ok"}},
    }
    prompt = (
        'This is a provider conformance test using no private data. Return '
        'exactly one JSON object: {"status":"ok"}.'
    )
    metadata: dict[str, Any] = {}
    if route_id == "single_strong_model":
        output_schema["required"].extend(
            ["file_marker", "file_sha256", "vision_label"]
        )
        output_schema["properties"].update(
            {
                "file_marker": {"type": "string", "minLength": 1},
                "file_sha256": {"type": "string", "minLength": 64},
                "vision_label": {"type": "string", "minLength": 1},
            }
        )
        prompt = (
            f"Read the synthetic file at {context_path}. Use the shell to compute "
            "its SHA-256 digest. Inspect the supplied image and name its dominant "
            "color using one lowercase English color word. Return one JSON object "
            "with status, file_marker, file_sha256, and vision_label."
        )
        metadata["conformance_proof"] = {
            # Expected values never enter the prompt or output schema. A
            # schema-valid guess therefore cannot promote strong health.
            "expected_output": {
                "file_marker": marker,
                "file_sha256": context_sha256,
                "vision_label": "magenta",
            }
        }
    return {
        "prompt": prompt,
        "output_schema": output_schema,
        "image_paths": image_paths,
        "metadata": metadata,
    }


def _agent_route(config: dict[str, Any], agent_id: str) -> dict[str, Any]:
    resolved = AGENT_ALIASES.get(agent_id, agent_id)
    agents = config.get("agents", {})
    route = agents.get(resolved, {}) if isinstance(agents, dict) else {}
    return route if isinstance(route, dict) else {}


def _safe_trace_path(
    *,
    preferred: Path,
    fallback_root: Path,
) -> tuple[Path, str]:
    try:
        preferred.parent.mkdir(parents=True, exist_ok=True)
        return preferred, "runtime_profile"
    except OSError:
        fallback = fallback_root / preferred.name
        fallback.parent.mkdir(parents=True, exist_ok=True)
        return fallback, "local_fallback"


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Run one synthetic, schema-checked model call without logging prompt "
            "or response content."
        )
    )
    parser.add_argument("--profile", default=None)
    parser.add_argument("--agent", default="critic")
    parser.add_argument(
        "--provider",
        choices=("cpa_chatgpt", "gemini_api_key", "vertex_gemini", "codex"),
        default=None,
        help="Restrict the smoke test to one provider instead of route fallback.",
    )
    parser.add_argument(
        "--config",
        default=str(ROOT / "config" / "research-agents.yaml"),
    )
    parser.add_argument("--trace-path", default=None)
    parser.add_argument("--timeout", type=float, default=None)
    parser.add_argument(
        "--route",
        default="single_strong_model",
        help="Named capability route from config/research-agents.yaml.",
    )
    parser.add_argument(
        "--no-content-log",
        action="store_true",
        help="Required compatibility flag; content logging is always disabled.",
    )
    args = parser.parse_args()

    profile = resolve_runtime_profile(
        profile_name=args.profile,
        repo_root=ROOT,
        load_secret_env=False,
    )
    base_env = dict(os.environ)
    base_env.update(profile.safe_env())
    runtime_env_result = read_runtime_env_files(
        repo_root=ROOT,
        base_env=base_env,
    )
    runtime_env = runtime_env_result["environment"]
    health_path, health_authority = _safe_trace_path(
        preferred=profile.paths["data"] / "model-provider-health.json",
        fallback_root=ROOT
        / "artifacts"
        / "model-provider-smoke"
        / f"health-{profile.name}",
    )
    runtime_env.setdefault("GETINFO_MODEL_HEALTH_FILE", str(health_path))
    config_path = Path(args.config).expanduser().resolve()
    config = load_data(config_path)
    resolved_agent_id = AGENT_ALIASES.get(args.agent, args.agent)
    registry = ModelRegistry.from_config(
        config_path,
        env=runtime_env,
        agent_id=resolved_agent_id,
    )
    if args.provider:
        registry = ModelRegistry(
            tuple(
                driver
                for driver in registry.drivers
                if driver.capabilities().provider == args.provider
            )
        )
    agent_route = _agent_route(config, args.agent)
    preferred_provider = str(
        args.provider or agent_route.get("provider") or ""
    ).strip()
    preferred = (preferred_provider,) if preferred_provider else ()
    run_id = new_run_id("model_smoke")
    preferred_trace = (
        Path(args.trace_path).expanduser()
        if args.trace_path
        else profile.paths["artifacts"]
        / "model-provider-smoke"
        / f"{run_id}.jsonl"
    )
    trace_path, trace_authority = _safe_trace_path(
        preferred=preferred_trace,
        fallback_root=ROOT / "artifacts" / "model-provider-smoke",
    )
    requirements = load_capability_route(config_path, args.route)
    fixture_root = trace_path.parent / f"{run_id}-fixture"
    probe = _build_synthetic_probe(
        fixture_root,
        route_id=args.route,
        requires_vision_input=requirements.requires_vision_input,
    )
    request = ModelRequest(
        request_id=run_id,
        agent_id=resolved_agent_id,
        prompt=probe["prompt"],
        output_schema=probe["output_schema"],
        timeout_seconds=float(args.timeout or agent_route.get("timeout") or 180),
        no_content_log=True,
        tools=requirements.requires_tools,
        image_paths=probe["image_paths"],
        metadata={
            "profile": profile.name,
            "synthetic_input": True,
            **probe["metadata"],
        },
    )
    result = run_model_provider_smoke(
        registry=registry,
        requirements=requirements,
        policy=RoutingPolicy(
            preferred_providers=preferred,
            # This command itself performs the live proof. Normal research
            # routing keeps configured-only and degraded providers disabled.
            allow_configured_health=True,
            allow_degraded_health=True,
            allow_unverified_capability_probe=True,
        ),
        request=request,
        trace_path=trace_path,
    )
    safe_result = {
        **result,
        "profile": profile.name,
        "agent": request.agent_id,
        "route": args.route,
        "tracePath": str(trace_path),
        "traceAuthority": trace_authority,
        "healthReceiptPath": str(health_path),
        "healthReceiptAuthority": health_authority,
        "loadedEnvFileCount": runtime_env_result["loadedPathCount"],
        "contentLogged": False,
    }
    print(json.dumps(safe_result, ensure_ascii=False, indent=2, sort_keys=True))
    if result["status"] == "pass":
        return 0
    if result["status"] == "blocked_model_unavailable":
        return 2
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
