"""Tests for pluggable AgentRuntime, CitationVerifier, InvestigationService, and Demo app."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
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
    from getinfo.workbench.agent_tools import FailClosedBudgetGuard

    budget = FailClosedBudgetGuard(tmp_path / "runs.sqlite").status()
    assert budget["pending"] is False and budget["calls"] == 1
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
        assert len(items) == 5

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
        openai = next(i for i in items if "Production monitoring" in i["title"])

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

        # 3. Local Graph reflects real Reading Stream relations and live-grows with new verified draft edges
        graph_before = client.get("/api/v1/workbench/demo/graph").json()
        edge_kinds_before = {e["kind"] for e in graph_before["edges"]}
        assert {"published", "source_link", "cites", "hypothesis"} <= edge_kinds_before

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


def test_portable_reading_stream_real_ui_and_ion_agents_api(tmp_path: Path):
    """End-to-end verification of the real React Reading Stream UIX + portable backend + Agents API Ion tools."""
    from fastapi.testclient import TestClient
    from uuid import uuid4

    from getinfo.workbench.demo_launcher import create_demo_app

    # Mock OpenAI Agents API responses in sequence:
    # 1) /tools/converse -> grounded with passage "1"
    # 2) /tools/synthesize -> 3-claim synthesis with r1 and p1
    # 3) /tools/agent -> query rewrite to "Azure Cobalt 200"
    replies = iter([
        json.dumps({
            "kind": "grounded",
            "answer": '关键线上改动必须由人类审批者授权后才能执行。\n\n[{"source_type":"local","quote":"In high-impact production changes"}]',
            "citation": "1",
        }, ensure_ascii=False),
        json.dumps({
            "report_fact": "MIT News 报道该方法在厨房重排任务中约达 86% 成功率。",
            "report_citation": "r1",
            "paper_fact": "论文在 12 项仿真基准上的跨任务平均成功率为 74.2%。",
            "paper_citation": "p1",
            "inference": "报道突出单任务演示成绩，而论文给出跨任务均值，两者口径不同且非独立复现。",
            "inference_report": "r1",
            "inference_paper": "p1",
        }, ensure_ascii=False),
        json.dumps({"query": "Azure Cobalt 200"}, ensure_ascii=False),
    ])
    deleted_sessions: list[str] = []
    call_counter = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/v1/agents/sessions":
            call_counter["n"] += 1
            sid = f"sess_ion_{call_counter['n']}"
            return httpx.Response(201, json={"id": sid, "status": "idle", "agent": {"model": "gpt-6.2-sol"}, "usage": {"input_tokens": 50, "output_tokens": 20}})
        if request.method == "GET" and request.url.path.endswith("/items"):
            return httpx.Response(200, json={
                "data": [{
                    "type": "message",
                    "role": "assistant",
                    "phase": "final_answer",
                    "content": [{"type": "output_text", "text": next(replies)}],
                }]
            })
        if request.method == "DELETE" and "/v1/agents/sessions/" in request.url.path:
            deleted_sessions.append(request.url.path.rsplit("/", 1)[-1])
            return httpx.Response(200, json={"deleted": True})
        return httpx.Response(404)

    runtime = OpenAIAgentsApiRuntime(
        api_key="sk-proj-fake-key",
        agent_id="agent_6b155abf9a3c81919034802ebefa502f",
        transport=httpx.MockTransport(handler),
        poll_interval_seconds=0.0,
    )
    app = create_demo_app(tmp_path / "rs-demo", external_runtime=runtime)

    with TestClient(app, base_url="http://127.0.0.1") as client:
        # 1. Serves compiled real React Reading Stream UI + assets
        home = client.get("/")
        assert home.status_code == 200
        assert "Orbisarium · 阅读台" in home.text
        asset_match = re.search(r"/assets/reading-stream-[\w-]+\.js", home.text)
        assert asset_match is not None
        assert client.get(asset_match.group(0)).status_code == 200

        # 2. Reading Stream view, publisher logos, library candidates
        rs = client.get("/api/v1/workbench/reading-stream").json()
        assert rs["assistedSearchAvailable"] is True
        assert rs["assistedSearchProvider"] == "openai"
        assert len(rs["items"]) == 7
        by_pub_kind = {(i["publisher"], i["kind"]): i for i in rs["items"]}
        openai_item = by_pub_kind[("OpenAI Developers", "original")]
        mit_item = by_pub_kind[("MIT News", "original")]
        report_item = by_pub_kind[("Orbisarium", "report")]

        logo_resp = client.get(openai_item["avatarUrl"])
        assert logo_resp.status_code == 200

        lib = client.get("/api/v1/workbench/reading-stream/library").json()
        assert len(lib["candidates"]) >= 2

        token = client.get("/api/v1/workbench/session").json()["token"]
        headers = {"Origin": "http://127.0.0.1", "X-Workbench-Token": token}

        # 3. Deterministic local outline, dual-source reading note, and editable report copy
        outline = client.post(
            "/api/v1/workbench/reading-stream/tools/article",
            headers=headers,
            json={"query": "这篇文章有哪些章节？", "active": {"itemId": openai_item["id"], "versionId": openai_item["versionId"]}},
        )
        assert outline.status_code == 200
        assert outline.json()["status"] == "outline"

        note = client.post(
            "/api/v1/workbench/reading-stream/tools/note",
            headers=headers,
            json={
                "requestId": str(uuid4()),
                "active": {"itemId": openai_item["id"], "versionId": openai_item["versionId"]},
                "other": {"itemId": mit_item["id"], "versionId": mit_item["versionId"]},
            },
        )
        assert note.status_code == 200
        note_id = note.json()["id"]
        assert client.get(f"/api/v1/workbench/reading-stream/notes/{note_id}", headers=headers).status_code == 200

        ed = client.post(
            "/api/v1/workbench/reading-stream/editorial/read",
            headers=headers,
            json={"itemId": report_item["id"], "versionId": report_item["versionId"]},
        )
        assert ed.status_code == 200 and ed.json()["revision"] == 0

        # 4. Ion OpenAI Agents API endpoints: /tools/converse, /tools/synthesize, /tools/agent
        conv = client.post(
            "/api/v1/workbench/reading-stream/tools/converse",
            headers=headers,
            json={
                "query": "文中对人工审批有什么要求？",
                "active": {"itemId": openai_item["id"], "versionId": openai_item["versionId"]},
                "history": [],
            },
        )
        assert conv.status_code == 200
        conv_data = conv.json()
        assert conv_data["kind"] == "grounded"
        assert "source_type" not in conv_data["answer"]
        assert conv_data["citation"] is not None
        assert conv_data["citation"]["quote"] in next(
            s["body"] for s in openai_item["sections"] if s["id"] == conv_data["citation"]["sectionId"]
        )

        synth = client.post(
            "/api/v1/workbench/reading-stream/tools/synthesize",
            headers=headers,
            json={
                "query": "综合这篇报道和它引用的论文：各自提供了什么？",
                "active": {"itemId": mit_item["id"], "versionId": mit_item["versionId"]},
            },
        )
        assert synth.status_code == 200
        synth_data = synth.json()
        assert synth_data["status"] == "synthesized"
        assert [c["kind"] for c in synth_data["claims"]] == ["report_fact", "paper_fact", "inference"]

        agent_search = client.post(
            "/api/v1/workbench/reading-stream/tools/agent",
            headers=headers,
            json={"query": "找微软关于芯片工具执行的公告", "referenceDate": "2026-12-06"},
        )
        assert agent_search.status_code == 200
        assert len(agent_search.json()["search"]["candidates"]) >= 1

        # All 3 remote sessions cleaned up & audited in SQLite wb_investigation_runs
        assert len(deleted_sessions) == 3
        runs = client.get("/api/v1/workbench/agent-investigations").json()["items"]
        assert len(runs) == 3


def test_portable_reading_stream_offline_mode_without_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from fastapi.testclient import TestClient
    from getinfo.workbench.demo_launcher import create_demo_app

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ORBISARIUM_AGENT_ID", raising=False)
    app = create_demo_app(tmp_path / "rs-offline", env_path=tmp_path / "missing.env")

    with TestClient(app, base_url="http://127.0.0.1") as client:
        rs = client.get("/api/v1/workbench/reading-stream").json()
        assert rs["assistedSearchAvailable"] is False
        assert rs["assistedSearchProvider"] is None
        token = client.get("/api/v1/workbench/session").json()["token"]
        headers = {"Origin": "http://127.0.0.1", "X-Workbench-Token": token}
        # Local search still works offline
        search = client.post(
            "/api/v1/workbench/reading-stream/tools/search",
            headers=headers,
            json={"query": "Cobalt 200", "referenceDate": "2026-12-06"},
        )
        assert search.status_code == 200 and search.json()["status"] == "found"
        # External converse cleanly returns 503 reading_agent_disabled
        conv = client.post(
            "/api/v1/workbench/reading-stream/tools/converse",
            headers=headers,
            json={"query": "你好", "active": None, "history": []},
        )
        assert conv.status_code == 503 and conv.json()["detail"] == "reading_agent_disabled"


def test_prefix_kv_cache_composer_is_order_invariant():
    from getinfo.workbench.agent_runtime import compose_prefixed_prompt

    src_a = {"itemId": "item_b", "versionId": "ver_002", "body": "Beta text"}
    src_b = {"itemId": "item_a", "versionId": "ver_001", "body": "Alpha text"}
    p1, k1 = compose_prefixed_prompt(l0_protocol="SYS", l1_sources=[src_a, src_b], l2_dynamic={"q": "Q1"})
    p2, k2 = compose_prefixed_prompt(l0_protocol="SYS", l1_sources=[src_b, src_a], l2_dynamic={"q": "Q2"})
    assert k1 == k2
    # Byte-identical [L0 + L1] prefix across different turns and input orderings
    prefix1 = p1.split("[L2:TURN_INPUT]")[0]
    prefix2 = p2.split("[L2:TURN_INPUT]")[0]
    assert prefix1 == prefix2


def test_agent_tools_kernel_scoring_entity_graph_multimodel_and_revision_demo(tmp_path: Path):
    """Verify AgentToolHarness, FailClosedBudgetGuard, Kernel 5-dim scoring, Entity Graph, multi-model & UC-07 demo."""
    from fastapi.testclient import TestClient
    from getinfo.workbench.agent_tools import BudgetBlockedError, FailClosedBudgetGuard
    from getinfo.workbench.demo_launcher import create_demo_app

    seen_payloads: list[dict] = []
    replies = iter([
        json.dumps({"kind": "grounded", "answer": "关键生产变更前必须由人类审批把关。", "citation": "1"}, ensure_ascii=False),
        (
            "## 核心判断\n高影响变更须经人类审批授权。\n\n## 各原文依据\n见摘录 1。\n\n"
            '[{"source_type":"local","sectionId":"1","quote":"In high-impact production changes, a human approver should be the gatekeeper and authorize the solution before any write command or rollback executes.","claim_kind":"fact"}]'
        ),
    ])

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/v1/agents/sessions":
            seen_payloads.append(json.loads(request.content.decode("utf-8")))
            return httpx.Response(201, json={"id": f"sess_mm_{len(seen_payloads)}", "status": "idle", "agent": {"model": "gpt-6-luna"}})
        if request.method == "GET" and request.url.path.endswith("/items"):
            return httpx.Response(200, json={
                "data": [{"type": "message", "role": "assistant", "phase": "final_answer", "content": [{"type": "output_text", "text": next(replies)}]}]
            })
        if request.method == "DELETE":
            return httpx.Response(200, json={"deleted": True})
        return httpx.Response(404)

    runtime = OpenAIAgentsApiRuntime(
        api_key="sk-proj-fake-key",
        agent_id="agent_6b155abf9a3c81919034802ebefa502f",
        transport=httpx.MockTransport(handler),
        poll_interval_seconds=0.0,
    )
    app = create_demo_app(tmp_path / "full-suite", external_runtime=runtime)

    with TestClient(app, base_url="http://127.0.0.1") as client:
        rs = client.get("/api/v1/workbench/reading-stream").json()
        # 1. Multi-model catalog & Kernel 5-dim scores returned cleanly
        model_ids = [m["id"] for m in rs["agentModels"]]
        assert model_ids == ["local", "ion-fast", "ion-sol", "ion-astra", "verifier-agent"]
        assert rs["defaultAgentModel"] == "ion-sol"
        assert len(rs["kernelScores"]["items"]) == 7
        assert sum(rs["kernelScores"]["counts"].values()) == 7

        # 2. Entity & Watched-Object Graph merges publishers, articles, and watched profiles (Lilian Weng / Steph Ango)
        eg = client.get("/api/v1/workbench/reading-stream/entity-graph").json()
        assert eg["contractVersion"] == "orbisarium-entity-graph.v1"
        node_ids = {n["id"] for n in eg["nodes"]}
        assert {"person_lilian_weng", "person_steph_ango"} <= node_ids
        edge_epistemics = {e["epistemic"] for e in eg["edges"]}
        assert {"supported", "semantic", "candidate", "hypothesis"} <= edge_epistemics

        # 3. Controlled Agent ToolHarness catalog & direct invocation
        cat = client.get("/api/v1/workbench/reading-stream/tools/catalog").json()
        assert len(cat["tools"]) == 6
        assert cat["budget"]["failClosedLocked"] is False

        token = client.get("/api/v1/workbench/session").json()["token"]
        headers = {"Origin": "http://127.0.0.1", "X-Workbench-Token": token}
        openai_item = next(i for i in rs["items"] if i["publisher"] == "OpenAI Developers")

        scored_call = client.post(
            "/api/v1/workbench/reading-stream/tools/invoke",
            headers=headers,
            json={"tool": "score_signal_value", "args": {"itemId": openai_item["id"]}},
        )
        assert scored_call.status_code == 200
        assert scored_call.json()["receipt"]["status"] == "ok"

        denied_call = client.post(
            "/api/v1/workbench/reading-stream/tools/invoke",
            headers=headers,
            json={"tool": "drop_database", "args": {}},
        )
        assert denied_call.status_code == 403

        # 4. Multi-model routing: ion-fast -> gpt-6-luna inline; verifier-agent -> saved agent_id + markdown verifier parser
        fast_resp = client.post(
            "/api/v1/workbench/reading-stream/tools/converse",
            headers=headers,
            json={"query": "人工审批要求？", "active": {"itemId": openai_item["id"], "versionId": openai_item["versionId"]}, "history": [], "model": "ion-fast"},
        )
        assert fast_resp.status_code == 200
        fast_body = fast_resp.json()
        assert fast_body["kind"] == "grounded"
        assert "Ion · Fast" in fast_body["modelLabel"]
        assert len(fast_body["toolTrace"]) == 2
        assert seen_payloads[0]["agent"]["model"] == "gpt-6-luna"

        ver_resp = client.post(
            "/api/v1/workbench/reading-stream/tools/converse",
            headers=headers,
            json={"query": "人工审批要求？", "active": {"itemId": openai_item["id"], "versionId": openai_item["versionId"]}, "history": [], "model": "verifier-agent"},
        )
        assert ver_resp.status_code == 200
        ver_body = ver_resp.json()
        assert ver_body["kind"] == "grounded"
        assert "source_type" not in ver_body["answer"]
        assert seen_payloads[1]["agent_id"] == "agent_6b155abf9a3c81919034802ebefa502f"

        # 5. UC-07 V1 -> V2 revision demo + reset
        sim = client.post(
            "/api/v1/workbench/reading-stream/demo/revision",
            headers=headers,
            json={"action": "simulate"},
        )
        assert sim.status_code == 200
        sim_data = sim.json()
        assert sim_data["revised"] is True
        assert sim_data["staleGuardStatus"] == 409
        assert sim_data["previousVersionId"] != sim_data["currentVersionId"]

        rst = client.post(
            "/api/v1/workbench/reading-stream/demo/revision",
            headers=headers,
            json={"action": "reset"},
        )
        assert rst.status_code == 200 and rst.json()["revised"] is False

    # 6. Fail-closed budget guard blocks concurrent/unconfirmed call until confirmed
    guard = FailClosedBudgetGuard(tmp_path / "budget.sqlite", limit_micro_usd=50_000, call_estimate_micro_usd=30_000)
    guard.reserve()
    with pytest.raises(BudgetBlockedError):
        guard.reserve()  # pending=1 blocks fail-closed
    guard.confirm()
    with pytest.raises(BudgetBlockedError):
        guard.reserve()  # 30k + 30k > 50k limit blocks fail-closed


def test_uncertain_session_creation_is_not_replayed_and_locks_portable_budget(tmp_path):
    from getinfo.workbench.agent_tools import BudgetBlockedError, FailClosedBudgetGuard

    def lose_response(request):
        calls.append((request.method, request.url.path))
        raise httpx.ReadError("response unavailable", request=request)

    calls = []
    runtime = OpenAIAgentsApiRuntime(api_key="test", transport=httpx.MockTransport(lose_response))
    db = tmp_path / "workbench.sqlite"
    service = InvestigationService(db, external_runtime=runtime)
    with pytest.raises(RuntimeError, match="transport failed"):
        service.run(question="What is the limitation?", sources=_sample_sources(), allow_external=True)
    assert calls == [("POST", "/v1/agents/sessions")]
    guard = FailClosedBudgetGuard(db)
    assert guard.status()["pending"] is True
    with pytest.raises(BudgetBlockedError):
        guard.reserve()
    reopened = InvestigationService(db, external_runtime=runtime)
    with pytest.raises(BudgetBlockedError):
        reopened.run(question="Try again?", sources=_sample_sources(), allow_external=True)
    assert len(calls) == 1
    assert reopened.run(question="Read locally", sources=_sample_sources())["modelUsed"] is False


def test_launcher_includes_upper_port_boundary(monkeypatch):
    from getinfo.workbench import demo_launcher
    from unittest.mock import MagicMock
    sock = MagicMock()
    monkeypatch.setattr(demo_launcher.socket, "socket", lambda *args: sock)
    assert demo_launcher._find_available_port(65535) == 65535
    sock.__enter__.return_value.bind.assert_called_once_with(("127.0.0.1", 65535))
