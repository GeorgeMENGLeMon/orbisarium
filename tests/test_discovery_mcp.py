import asyncio
import os
import sys
from pathlib import Path

import pytest

pytest.importorskip("mcp")


def test_real_stdio_adapter_lists_only_safe_tools_and_persists_a_context_call(tmp_path):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    from getinfo.discovery.investigations import Investigations
    from getinfo.workbench.store import WorkbenchStore

    jobs = Investigations(WorkbenchStore(tmp_path))
    task = jobs.enqueue("Investigate provenance-aware Agent Memory")
    jobs.store.update_job(task["id"], "running", [])
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")}
    params = StdioServerParameters(command=sys.executable,
             args=["-m", "getinfo.discovery.mcp_server", "--root", str(tmp_path), "--run-id", task["id"]], env=env)

    async def check():
        async with stdio_client(params) as streams:
            async with ClientSession(*streams) as session:
                await session.initialize()
                listed = await session.list_tools()
                names = {tool.name for tool in listed.tools}
                assert {"search_library", "capture_public_source", "store_analysis"} <= names
                assert not {"commit_proposal", "execute_sql", "read_file", "capture_allowed_source"} & names
                response = await session.call_tool("get_investigation_context", {})
                assert response.isError is False
                assert "Investigate provenance-aware Agent Memory" in response.content[0].text
                import json
                wire = json.loads(response.content[0].text)
                assert wire["budget"]["businessCallsRemaining"] == 39
                assert wire["result"]["runId"] == task["id"]
                denied = await session.call_tool("commit_proposal", {"approved": True})
                assert denied.isError is True

    asyncio.run(check())
    assert len(jobs.audit(task["id"]).calls) == 1
