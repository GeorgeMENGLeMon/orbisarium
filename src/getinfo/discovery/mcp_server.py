"""Stdio-only MCP adapter over the same ResearchTools/application services."""
from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path


def main():
    from mcp.server.lowlevel import Server
    from mcp.server.stdio import stdio_server
    from mcp.types import Tool, ToolAnnotations, TextContent, CallToolResult
    from pydantic import ValidationError
    from getinfo.discovery.investigations import Investigations, InvestigationTools
    from getinfo.workbench.store import WorkbenchStore

    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--run-id", required=True)
    args = parser.parse_args()
    jobs = Investigations(WorkbenchStore(args.root))
    jobs.get(args.run_id)
    gateway = InvestigationTools(jobs, args.run_id)
    server = Server("getinformation")
    inventory = {t["name"]: t for t in gateway.inventory()}

    @server.list_tools()
    async def list_tools():
        return [Tool(name=t["name"], description=t["description"], inputSchema=t["parameters"],
                     annotations=ToolAnnotations(
                         readOnlyHint=t["name"].startswith(("get_", "list_", "search_", "read_")),
                         destructiveHint=False,
                         openWorldHint=t["name"] == "capture_public_source"))
                for t in inventory.values()]

    @server.call_tool()
    async def call_tool(name, arguments):
        try:
            if name not in inventory:
                raise PermissionError("Tool is not exposed")
            value = gateway.invoke(name, arguments or {})
            reserved = [event for event in jobs.events(args.run_id) if event["type"] == "tool_reserved"]
            wire = {"result": value, "budget": {
                "businessCallsRemaining": max(0, 40-len(reserved)),
                "publicCapturesRemaining": max(0, 20-sum(e["value"]["name"] == "capture_public_source" for e in reserved))}}
            return CallToolResult(content=[TextContent(type="text", text=json.dumps(wire, ensure_ascii=False))])
        except Exception as exc:
            error = {"type": type(exc).__name__, "retryable": isinstance(exc, TimeoutError)}
            if getattr(exc, "access_status", None):
                error["accessStatus"] = exc.access_status
            if isinstance(exc, ValidationError):
                error["issues"] = [{"field": ".".join(map(str, e["loc"])), "code": e["type"]}
                                   for e in exc.errors(include_input=False, include_context=False)][:10]
            # Error messages may include paths, source text or credentials. They
            # remain host-side; the model receives codes and field names only.
            return CallToolResult(isError=True, content=[TextContent(type="text", text=json.dumps({"ok": False, "error": error}))])

    async def run():
        async with stdio_server() as streams:
            await server.run(*streams, server.create_initialization_options())

    asyncio.run(run())


if __name__ == "__main__":
    main()
