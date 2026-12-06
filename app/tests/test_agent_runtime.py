"""Tests for pluggable AgentRuntime, CitationVerifier, InvestigationService, and Demo app."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys

import httpx
import pytest
from fastapi.testclient import TestClient

from getinfo.workbench.agent_runtime import (
    AuthorizedSource,
    InvestigationService,
    LocalExcerptRuntime,
    OpenAIAgentsApiRuntime,
    extract_json_citations,
    load_local_agent_config,
    verify_citations,
)

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))
from run_orbisarium_demo import create_demo_app


def _sample_sources() -> list[AuthorizedSource]:
    return [
        AuthorizedSource(
            item_id="item_azure",
            version_id="ver_azure_v1",
            title="Azure Cobalt 200 基准说明",
            publisher="Microsoft Azure",
            url="https://azure.microsoft.com/example",
            sections=[
                {"id": "s1", "heading": "基准结论", "body": "部分 AI Agent 工具执行类负载的性能最高达到对照组的 1.5 倍。"},
            ],
        ),
        AuthorizedSource(
            item_id="item_openai",
            version_id="ver_openai_v1",
            title="OpenAI 生产值班案例",
            publisher="OpenAI Developers",
            url="https://developers.openai.com/example",
            sections=[
                {"id": "s1", "heading": "关键步骤", "body": "涉及线上配置或回滚的关键改动必须由人类工程师显式批准。"},
            ],
        ),
    ]


def test_citation_verifier_separates_verified_hallucinated_and_web():
    sources = _sample_sources()
    raw = [
        # Exact match in authorized version
        {"source_type": "local", "claim_kind": "fact", "itemId": "item_azure", "versionId": "ver_azure_v1",
         "sectionId": "s1", "quote": "最高达到对照组的 1.5 倍"},
        # Hallucinated quote not in source
        {"source_type": "local", "claim_kind": "fact", "itemId": "item_azure", "versionId": "ver_azure_v1",
         "sectionId": "s1", "quote": "平均整体缩短 50% 处置时间"},
        # Wrong versionId (stale / unauthorized version)
        {"source_type": "local", "claim_kind": "fact", "itemId": "item_openai", "versionId": "ver_openai_v2",
         "sectionId": "s1", "quote": "必须由人类工程师显式批准"},
        # Valid web source
        {"source_type": "web", "claim_kind": "gap", "quote": "外部对照文档", "url": "https://example.org/benchmark"},
        # Unsafe javascript: scheme rejected
        {"source_type": "web", "claim_kind": "gap", "quote": "恶意链接", "url": "javascript:alert(1)"},
    ]
    res = verify_citations(raw, sources)
    assert [c.verification for c in res] == [
        "verified_local",
        "unverified_local",
        "unverified_local",
        "web_unfetched",
        "unverified_local",
    ]
    assert res[3].url == "https://example.org/benchmark"
    assert res[4].url is None


def test_extract_json_citations_strips_trailing_block():
    md = '核心判断：局部提速不等于全程提速。\n\n```json\n{"citations":[{"source_type":"local","quote":"1.5 倍"}]}\n```'
    cleaned, cites = extract_json_citations(md)
    assert "```json" not in cleaned
    assert "核心判断" in cleaned
    assert len(cites) == 1 and cites[0]["quote"] == "1.5 倍"


def test_local_excerpt_runtime_and_sqlite_persistence(tmp_path):
    db = tmp_path / "runs.sqlite"
    svc = InvestigationService(db)
    run = svc.run(question="局部提速是否缩短全程？", sources=_sample_sources(), allow_external=False)
    assert run["modelUsed"] is False
    assert run["runtimeName"] == "local_excerpt"
    assert run["draftStatus"] == "unreviewed_draft"
    assert run["citationSummary"]["verifiedLocal"] == 2
    assert run["citationSummary"]["unverifiedLocal"] == 0

    # Reopen from a fresh service instance to verify SQLite durability
    svc2 = InvestigationService(db)
    reopened = svc2.get_run(run["id"])
    assert reopened["id"] == run["id"]
    assert reopened["citations"] == run["citations"]


def test_openai_agents_api_runtime_protocol_and_cleanup(tmp_path):
    calls: list[tuple[str, str]] = []
    poll_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal poll_count
        assert request.headers.get("openai-beta") == "agents=v1"
        assert request.headers.get("authorization") == "Bearer sk-proj-mock-unit-test"
        calls.append((request.method, request.url.path))
        if request.method == "POST" and request.url.path == "/v1/agents/sessions":
            body = json.loads(request.content)
            assert body["agent_id"] == "agent_test_123"
            assert body["environment"] == {"type": "none"}
            return httpx.Response(201, json={"id": "sess_mock_1", "status": "in_progress", "agent": {"model": "gpt-6.2-sol"}})
        if request.method == "GET" and request.url.path == "/v1/agents/sessions/sess_mock_1":
            poll_count += 1
            status = "idle" if poll_count >= 1 else "in_progress"
            return httpx.Response(200, json={
                "id": "sess_mock_1", "status": status, "error": None,
                "agent": {"model": "gpt-6.2-sol"},
                "usage": {"input_tokens": 500, "output_tokens": 120, "total_tokens": 620},
            })
        if request.method == "GET" and request.url.path == "/v1/agents/sessions/sess_mock_1/items":
            answer = (
                "### 核心判断\n工具执行提速不等于端到端处置提速。\n\n"
                '```json\n{"citations":['
                '{"source_type":"local","claim_kind":"fact","itemId":"item_azure","versionId":"ver_azure_v1","sectionId":"s1","quote":"最高达到对照组的 1.5 倍","url":null},'
                '{"source_type":"local","claim_kind":"fact","itemId":"item_openai","versionId":"ver_openai_v1","sectionId":"s1","quote":"必须由人类工程师显式批准","url":null}'
                "]}\n```"
            )
            return httpx.Response(200, json={"data": [
                {"type": "message", "role": "assistant", "phase": "final_answer",
                 "content": [{"type": "output_text", "text": answer}]}
            ]})
        if request.method == "DELETE" and request.url.path == "/v1/agents/sessions/sess_mock_1":
            return httpx.Response(200, json={"id": "sess_mock_1", "deleted": True})
        return httpx.Response(404)

    runtime = OpenAIAgentsApiRuntime(
        api_key="sk-proj-mock-unit-test",
        agent_id="agent_test_123",
        poll_interval_seconds=0.0,
        transport=httpx.MockTransport(handler),
    )
    svc = InvestigationService(tmp_path / "runs.sqlite", external_runtime=runtime)
    run = svc.run(question="对比两份原文", sources=_sample_sources(), allow_external=True)

    assert run["modelUsed"] is True
    assert run["runtimeName"] == "openai_agents_api"
    assert run["remoteSessionId"] == "sess_mock_1"
    assert run["remoteSessionDeleted"] is True
    assert run["usage"]["total_tokens"] == 620
    assert run["citationSummary"]["verifiedLocal"] == 2
    assert ("DELETE", "/v1/agents/sessions/sess_mock_1") in calls


def test_load_local_agent_config_rejects_world_readable_file(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    env_file = tmp_path / ".env.local"
    env_file.write_text("OPENAI_API_KEY=sk-proj-test\n", encoding="utf-8")
    os.chmod(env_file, 0o644)
    with pytest.raises(ValueError, match="chmod 600"):
        load_local_agent_config(env_file)


def test_demo_app_end_to_end_session_version_and_offline_guard(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ORBISARIUM_AGENT_ID", raising=False)
    app = create_demo_app(tmp_path / "state", env_path=tmp_path / "missing.env")
    with TestClient(app, base_url="http://127.0.0.1") as client:
        assert client.get("/").status_code == 200
        status = client.get("/api/v1/workbench/agent-investigations/status").json()
        assert status["externalAvailable"] is False
        assert "api_key" not in json.dumps(status).lower()

        items = client.get("/api/v1/workbench/timeline").json()["items"]
        assert len(items) == 3

        # Write without local session must be blocked (403)
        no_sess = client.post(
            "/api/v1/workbench/agent-investigations",
            json={"question": "测试", "sources": [{"itemId": items[0]["id"], "versionId": items[0]["versionId"]}]},
        )
        assert no_sess.status_code == 403

        # Obtain same-origin session
        tok = client.get("/api/v1/workbench/session").json()["token"]
        headers = {"Origin": "http://127.0.0.1", "x-workbench-token": tok}

        # Stale version must be rejected (409)
        stale = client.post(
            "/api/v1/workbench/agent-investigations",
            headers=headers,
            json={"question": "测试", "sources": [{"itemId": items[0]["id"], "versionId": "stale_ver"}]},
        )
        assert stale.status_code == 409

        # External requested without API key must fail cleanly (503)
        no_key = client.post(
            "/api/v1/workbench/agent-investigations",
            headers=headers,
            json={
                "question": "测试",
                "sources": [{"itemId": items[0]["id"], "versionId": items[0]["versionId"]}],
                "allowExternal": True,
            },
        )
        assert no_key.status_code == 503

        # Offline local excerpt works with zero key (201) and persists
        created = client.post(
            "/api/v1/workbench/agent-investigations",
            headers=headers,
            json={
                "question": "对比两份材料",
                "sources": [
                    {"itemId": items[0]["id"], "versionId": items[0]["versionId"]},
                    {"itemId": items[1]["id"], "versionId": items[1]["versionId"]},
                ],
                "allowExternal": False,
            },
        )
        assert created.status_code == 201
        run = created.json()
        assert run["modelUsed"] is False
        assert run["citationSummary"]["verifiedLocal"] == 2
        reopened = client.get(f"/api/v1/workbench/agent-investigations/{run['id']}").json()
        assert reopened["id"] == run["id"]


def test_closed_loop_blocks_revision_stale_409_and_live_local_graph(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ORBISARIUM_AGENT_ID", raising=False)
    app = create_demo_app(tmp_path / "state", env_path=tmp_path / "missing.env")
    with TestClient(app, base_url="http://127.0.0.1") as client:
        tok = client.get("/api/v1/workbench/session").json()["token"]
        headers = {"Origin": "http://127.0.0.1", "x-workbench-token": tok}
        items = client.get("/api/v1/workbench/timeline").json()["items"]
        azure = next(i for i in items if "Cobalt 200" in i["title"])
        openai = next(i for i in items if "生产值班" in i["title"])

        # 1. Exact Markdown block anchor matches WorkbenchStore.create_annotation UTF-16 check
        blocks = client.get(f"/api/v1/workbench/demo/events/{azure['id']}/blocks").json()
        assert blocks["revised"] is False
        para = next(b for b in blocks["blocks"] if b["kind"] == "paragraph")
        quote = para["text"][2:14]
        annot_resp = client.post(
            f"/api/v1/workbench/events/{azure['id']}/annotations",
            headers=headers,
            json={
                "versionId": blocks["versionId"],
                "bodyHash": blocks["bodyHash"],
                "blockId": para["blockId"],
                "startOffset": 2,
                "endOffset": 14,
                "quoteText": quote,
                "note": "核对最高 1.5 倍口径",
            },
        )
        assert annot_resp.status_code == 201

        # 2. Simulate real V1 -> V2 revision: old annotation moves to stale; old versionId position gets 409
        rev_resp = client.post(
            f"/api/v1/workbench/demo/events/{azure['id']}/simulate-revision",
            headers=headers,
        )
        assert rev_resp.status_code == 200
        rev = rev_resp.json()
        assert rev["previousVersionId"] != rev["currentVersionId"]
        assert rev["activeAnnotations"] == 0
        assert rev["staleAnnotations"] == 1

        stale_pos = client.patch(
            f"/api/v1/workbench/events/{azure['id']}/state",
            headers=headers,
            json={"position": 420, "versionId": rev["previousVersionId"]},
        )
        assert stale_pos.status_code == 409
        assert "reading position version mismatch" in stale_pos.text

        # 3. Local Graph reflects publishers, sources, cross_check, gap, and live-grows with new verified draft edges
        graph_before = client.get("/api/v1/workbench/demo/graph").json()
        edge_kinds_before = {e["kind"] for e in graph_before["edges"]}
        assert {"published", "cross_check", "benchmark_ref", "evidence_gap"} <= edge_kinds_before

        draft = client.post(
            "/api/v1/workbench/agent-investigations",
            headers=headers,
            json={
                "question": "对比工具提速与值班审批流程",
                "sources": [
                    {"itemId": azure["id"], "versionId": rev["currentVersionId"]},
                    {"itemId": openai["id"], "versionId": openai["versionId"]},
                ],
                "allowExternal": False,
            },
        ).json()
        graph_after = client.get("/api/v1/workbench/demo/graph").json()
        assert any(n["id"] == draft["id"] and n["kind"] == "draft" for n in graph_after["nodes"])
        verified_edges = [e for e in graph_after["edges"] if e["kind"] == "verified_citation" and e["source"] == draft["id"]]
        assert len(verified_edges) == 2
