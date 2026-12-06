"""Offline HTTP contract; never start a provider or use workstation credentials."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date
import json
import sqlite3
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from getinfo.workbench import reading_stream
from getinfo.workbench import reading_agent_budget as budget, reading_stream_agent as agent
from getinfo.workbench.store import WorkbenchStore
from getinfo.workbench.app import create_workbench_app
from test_reading_stream_demo import edition


BASE = "http://127.0.0.1:5251"
PATH = reading_stream.PREFIX + "/tools/agent"
ANSWER = reading_stream.PREFIX + "/tools/answer"
CONVERSE = reading_stream.PREFIX + "/tools/converse"
SYNTHESIZE = reading_stream.PREFIX + "/tools/synthesize"
REAL_POST = agent.post_responses


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    monkeypatch.setattr(agent, "HTTPSConnection", lambda *a, **kw: pytest.fail("Unexpected HTTPS"))


@pytest.fixture
def ledger(tmp_path, monkeypatch):
    path = tmp_path.resolve() / "budget.sqlite"
    monkeypatch.setattr(budget, "project_ledger_path", lambda: path)
    return path


def balance(path):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        return db.execute("SELECT committed, pending FROM budget").fetchone()


class Provider:
    """A simulated Responses peer. Only the HTTPS call is replaced."""
    def __init__(self):
        self.requests = []
        self.query = "azure"
        self.change = lambda data: None

    def post(self, body, key):
        payload = json.loads(body)
        self.requests.append(payload)
        assert key.get_secret_value() == "sk-proj-offline-fixture"
        name = payload["tools"][0]["name"]
        if name == "search_reading_stream":
            args = {"query": self.query}
        elif name == "answer_from_article":
            evidence = json.loads(payload["input"][0]["content"])["passages"]
            args = {"answer": "Azure evidence.", "citation": evidence[0]["id"]}
        elif name == "continue_reader_conversation":
            request = json.loads(payload["input"][0]["content"])
            passages = (request.get("document") or {}).get("passages", [])
            args = {"kind": "grounded" if passages else "reply", "answer": "Conversational answer.",
                    "citation": passages[0]["id"] if passages else ""}
        elif name == "synthesize_linked_sources":
            a, b = json.loads(payload["input"][0]["content"])["sources"]
            anchor_a, anchor_b = a["passages"][0]["id"], b["passages"][0]["id"]
            args = {"report_fact":"The report links the paper.", "report_citation":anchor_a,
                    "paper_fact":"The paper provides its own material.", "paper_citation":anchor_b,
                    "inference":"These sources are related; this is not an independent replication.",
                    "inference_report":anchor_a, "inference_paper":anchor_b}
        else:
            result = json.loads(payload["input"][-1]["output"])
            args = {k: result["candidates"][0][k] for k in ("itemId", "versionId")}
        call = {"type": "function_call", "call_id": "call_test", "arguments": json.dumps(args), "name": name}
        data = {"object": "response", "status": "completed", "service_tier": "default", "model": agent.MODEL,
                "output": [{"type": "reasoning", "id": "rs_test", "summary": []}, call],
                "usage": {"input_tokens": 240, "output_tokens": 65, "total_tokens": 305}}
        self.change(data)
        return data


@pytest.fixture
def enabled(edition, ledger, monkeypatch):
    root, _, _, rows = edition
    provider = Provider()
    monkeypatch.setattr(agent, "today", lambda: agent.REVIEWED)
    monkeypatch.setattr(agent, "post_responses", provider.post)
    monkeypatch.setattr(agent, "APPROVED_PUBLISHERS", {r["url"]: r["publisher"] for r in rows})
    budget.initialize_project_budget(reconciled_prior_micro_usd=123)
    app = create_workbench_app(root, reading_stream_demo=True, start_worker=False,
                               approved_reading_project_key="sk-proj-offline-fixture")
    with TestClient(app, base_url=BASE) as c:
        headers = session(c)
        provider.items = c.get(reading_stream.PREFIX).json()["items"]
        monkeypatch.setattr(WorkbenchStore, "connection", lambda *_: pytest.fail("Reader DB touched by request"))
        yield c, headers, provider


def session(client):
    token = client.get("/api/v1/workbench/session").json()["token"]
    return {"origin": BASE, "x-workbench-token": token}


def test_conversation_uses_recent_turns_and_exact_checked_in_idea(enabled, ledger):
    client, headers, peer = enabled
    idea = next(row for row in peer.items if row["kind"] == "idea")
    ref = {"itemId": idea["id"], "versionId": idea["versionId"]}
    history = [{"question":"What is the idea?", "answer":"An editorial hypothesis."}]
    body = {"query":"How would we test that?", "active":ref, "history":history}
    assert client.post(CONVERSE, json=body).status_code == 403
    stale = client.post(CONVERSE, headers=headers, json={**body, "active":{**ref, "versionId":"stale"}})
    assert stale.status_code == 409 and not peer.requests
    response = client.post(CONVERSE, headers=headers, json=body)
    assert response.status_code == 200, response.text
    reply = response.json()
    assert reply["kind"] == "grounded" and reply["active"] == ref and reply["documentKind"] == "idea"
    assert any(reply["citation"]["quote"] in s["body"] for s in idea["sections"])
    wire = json.loads(peer.requests[0]["input"][0]["content"])
    assert wire["history"] == history and wire["document"]["kind"] == "idea"
    assert balance(ledger) == (123 + agent.CALL_MICRO_USD, 0)


def test_conversation_without_document_can_reply_without_fabricating_a_citation(enabled):
    client, headers, _ = enabled
    response = client.post(CONVERSE, headers=headers, json={"query":"Hello"})
    assert response.status_code == 200
    assert response.json() == {"kind":"reply", "active":None, "documentKind":None,
                               "answer":"Conversational answer.", "citation":None}


def test_paid_answer_uses_only_current_original_and_attaches_verbatim_evidence(enabled, ledger):
    client, headers, peer = enabled
    item = next(row for row in peer.items if row["publisher"] == "azure")
    ref = {"itemId": item["id"], "versionId": item["versionId"]}
    assert client.post(ANSWER, json={"query": "azure", "active": ref}).status_code == 403
    stale = client.post(ANSWER, headers=headers, json={"query":"azure", "active": {**ref, "versionId":"stale"}})
    assert stale.status_code == 409 and not peer.requests
    reply = client.post(ANSWER, headers=headers, json={"query":"azure", "active": ref})
    assert reply.status_code == 200, reply.text
    answer = reply.json()
    assert answer["status"] == "answered" and answer["active"] == ref
    citation = answer["citation"]
    section = next(s for s in item["sections"] if s["id"] == citation["sectionId"])
    assert citation["quote"] in section["body"]
    assert peer.requests[0]["store"] is False and balance(ledger) == (123 + agent.CALL_MICRO_USD, 0)


def test_paid_answer_refuses_an_invented_citation_and_does_not_send_editorial(enabled):
    client, headers, peer = enabled
    def ref(item):
        return {"itemId": item["id"], "versionId": item["versionId"]}
    report = next(item for item in peer.items if item["kind"] == "report")
    assert client.post(ANSWER, headers=headers, json={"query":"What happened?", "active":ref(report)}).json()["status"] == "insufficient_evidence"
    assert not peer.requests
    original = next(item for item in peer.items if item["publisher"] == "azure")
    peer.change = lambda response: response["output"][-1].update(
        arguments='{"answer":"Unsupported model text.","citation":"999"}')
    answer = client.post(ANSWER, headers=headers, json={"query":"What happened?", "active":ref(original)}).json()
    assert answer["status"] == "insufficient_evidence"
    assert answer["citation"] is None and "Unsupported model text" not in answer["answer"]


def test_synthesis_binds_each_fact_and_both_sides_of_inference(enabled, ledger):
    client, headers, peer = enabled
    mit = next(item for item in peer.items if item["publisher"] == "mit")
    active = {"itemId":mit["id"], "versionId":mit["versionId"]}
    request = {"query":"Compare the report and its paper", "active":active}
    assert client.post(SYNTHESIZE, json=request).status_code == 403
    assert client.post(SYNTHESIZE, headers=headers, json={**request, "active":{**active, "versionId":"old"}}).status_code == 409
    assert not peer.requests
    reply = client.post(SYNTHESIZE, headers=headers, json=request)
    assert reply.status_code == 200, reply.text
    result = reply.json()
    assert result["status"] == "synthesized"
    assert [claim["kind"] for claim in result["claims"]] == ["report_fact", "paper_fact", "inference"]
    citations = [claim["citations"] for claim in result["claims"]]
    assert [len(refs) for refs in citations] == [1, 1, 2]
    assert [ref["itemId"] for ref in citations[-1]] == [citations[0][0]["itemId"], citations[1][0]["itemId"]]
    assert len({ref["versionId"] for ref in citations[-1]}) == 2
    for citation in (ref for refs in citations for ref in refs):
        item = next(i for i in peer.items if i["id"] == citation["itemId"] and i["versionId"] == citation["versionId"])
        assert any(s["id"] == citation["sectionId"] and citation["quote"] in s["body"] for s in item["sections"])
    assert balance(ledger) == (123 + agent.CALL_MICRO_USD, 0)


def test_synthesis_does_not_call_model_for_an_unlinked_item_or_publish_wrong_side(enabled):
    client, headers, peer = enabled
    def request(publisher):
        item = next(row for row in peer.items if row["publisher"] == publisher)
        return {"query":"Compare the report and its paper", "active":{"itemId":item["id"],"versionId":item["versionId"]}}
    missing = client.post(SYNTHESIZE, headers=headers, json=request("azure")).json()
    assert missing["status"] == "no_link" and not peer.requests
    def swap(response):
        action = response["output"][-1]
        args = json.loads(action["arguments"])
        args["inference_paper"] = args["inference_report"]
        action["arguments"] = json.dumps(args)
    peer.change = swap
    rejected = client.post(SYNTHESIZE, headers=headers, json=request("mit")).json()
    assert rejected["status"] == "insufficient_evidence" and rejected["claims"] == []


def test_evidence_keeps_result_after_the_named_entity_in_a_long_article():
    boilerplate = " ".join(f"Background detail {i} describes unrelated work on hardware design." for i in range(200))
    exact_quote = "The system picked up and put away cubes about 92 percent of the time."
    item = {"title":"Memory", "publisher":"Demo", "sections":[
        {"id":"intro","body":boilerplate},
        {"id":"result","body":"The trial measured Workspace Models. " + exact_quote},
    ]}
    candidates = agent.answer_passages(item, "Workspace Models 的成功率是多少？")
    assert any(c.sectionId == "result" and c.quote == exact_quote for c in candidates.values())


def test_ollama_uses_same_version_bound_loop_without_budget(edition, monkeypatch):
    from getinfo.workbench import reading_ollama

    root, *_ = edition
    requests = []

    def chat(messages):
        requests.append(messages)
        return "azure"

    monkeypatch.setattr(reading_ollama, "chat", chat)
    monkeypatch.setattr(budget, "reserve", lambda *_: pytest.fail("Local requests are not billed"))
    app = create_workbench_app(root, reading_stream_demo=True, start_worker=False, reading_ollama=True)
    with TestClient(app, base_url=BASE) as client:
        assert client.get(reading_stream.PREFIX).json()["assistedSearchProvider"] == "ollama"
        assert client.post(PATH, json={"query": "azure"}).status_code == 403
        reply = client.post(PATH, headers=session(client), json={"query": "azure"})
        assert reply.status_code == 200
        receipt = reply.json()
        assert receipt["intent"]["action"] == "open_in_reader"
        assert receipt["intent"]["versionId"] == receipt["search"]["candidates"][0]["versionId"]
        assert len(requests) == 1
        miss = client.post(PATH, headers=session(client), json={"query": "1990-01-01 published azure"})
        assert miss.json()["intent"] is None
        assert miss.json()["search"]["reasonCode"] == "date_conflict"


def test_ollama_outage_is_distinct_from_no_match(edition, monkeypatch):
    from getinfo.workbench import reading_ollama

    def unavailable(*args):
        raise reading_ollama.OllamaUnavailable

    monkeypatch.setattr(reading_ollama, "chat", unavailable)
    root, *_ = edition
    app = create_workbench_app(root, reading_stream_demo=True, start_worker=False, reading_ollama=True)
    with TestClient(app, base_url=BASE) as client:
        reply = client.post(PATH, headers=session(client), json={"query": "azure"})
        assert (reply.status_code, reply.json()) == (503, {"detail": "reading_ollama_unavailable"})


def test_disabled_and_auth(edition):
    root, *_ = edition
    with TestClient(create_workbench_app(root, reading_stream_demo=True, start_worker=False), base_url=BASE) as c:
        headers = session(c)
        for denied in [{}, {"origin": BASE}, {"x-workbench-token": headers["x-workbench-token"]},
                       {**headers, "origin": "https://elsewhere.example"}, {**headers, "sec-fetch-site": "cross-site"}]:
            assert c.post(PATH, headers=denied, json={"query": "azure"}).status_code == 403
        response = c.post(PATH, headers=headers, json={"query": "azure"})
        assert response.status_code == 503
        assert response.json() == {"detail": "reading_agent_disabled"}
        assert c.get(PATH, headers=headers).status_code == 403
        c.cookies.clear()
        c.cookies.set("workbench_session", headers["x-workbench-token"])
        assert c.post(PATH, headers=headers, json={"query": "azure"}).status_code == 403


def test_real_wire_loop_with_mock_provider_and_local_tool_contract(enabled, ledger):
    c, headers, peer = enabled
    request = {"query": "打开 azure", "referenceDate": "2026-12-05"}
    post = lambda path, data: c.post(path, headers=headers, json=data)
    local = post(reading_stream.PREFIX + "/tools/search", request).json()
    response = post(PATH, request)
    assert response.status_code == 200, response.text
    hit = local["candidates"][0]
    ref = {k: hit[k] for k in ("itemId", "versionId")}
    assert response.json() == {"search": local, "intent": post(reading_stream.PREFIX + "/tools/open", ref).json()}
    first, second = peer.requests
    assert json.loads(first["input"][0]["content"]) == request
    assert first["tools"][0]["name"] == "search_reading_stream"
    assert second["tools"][0]["name"] == "open_in_reader" and second["tool_choice"] == "auto"
    result = second["input"][-1]
    assert result["type"] == "function_call_output" and result["call_id"] == "call_test"
    item = json.loads(result["output"])["candidates"][0]
    assert set(item) == {"title", "publisher", "excerpt", "itemId", "versionId", "publishedAt"}
    assert item["excerpt"] in hit["excerpt"] and item["title"] == hit["title"]
    for sent in peer.requests:
        assert sent["model"] == agent.MODEL and sent["store"] is False
        assert sent["service_tier"] == "default" and sent["parallel_tool_calls"] is False
        assert "previous_response_id" not in sent
    assert balance(ledger) == (123 + 2 * agent.CALL_MICRO_USD, 0)


@pytest.mark.parametrize("q", ["body", "Unknown Desk 写 azure 的那篇", "azure by azure", "azure published 2000-01-01"])
def test_rewrite_cannot_discard_original_constraints(enabled, q):
    c, headers, peer = enabled
    reply = c.post(PATH, headers=headers, json={"query": q}).json()
    assert reply["intent"] is None and reply["search"]["status"] in ("ambiguous", "not_found")
    assert len(peer.requests) == 1


def test_discovery_from_model_only_requires_explicit_confirmation(enabled):
    c, headers, peer = enabled
    reply = c.post(PATH, headers=headers, json={"query":"not-in-this-edition"}).json()
    search = reply["search"]
    assert search["status"] == "ambiguous" and search["reasonCode"] == "confirmation_required"
    assert search["candidates"][0]["title"] == "azure" and reply["intent"] is None
    assert len(peer.requests) == 1
    peer.query = "no-such-item"
    reply = c.post(PATH, headers=headers, json={"query":"no-such-item"}).json()
    assert reply["search"]["status"] == "not_found" and reply["search"]["candidates"] == [] and reply["intent"] is None


def test_abstain_and_wrong_version(enabled):
    c, headers, peer = enabled
    def change(data):
        if data["output"][-1]["name"] == "open_in_reader":
            data["output"] = [{"type":"message","role":"assistant","content":[{"type":"output_text","text":"fake quote"}]}]
    peer.change = change
    reply = c.post(PATH, headers=headers, json={"query": "azure"}).json()
    assert reply["intent"] is None and reply["search"]["status"] == "ambiguous" and "fake quote" not in str(reply)
    def stale(data):
        call = data["output"][-1]
        if call["name"] == "open_in_reader":
            args = json.loads(call["arguments"])
            call["arguments"] = json.dumps({**args, "versionId": "stale"})
    peer.change = stale
    assert c.post(PATH, headers=headers, json={"query": "azure"}).status_code == 502


@pytest.mark.parametrize("bad", ["missing", "zero", "tiny", "tiny_output", "total", "over", "negative", "bool", "cache", "unknown",
                                  "model", "tier", "hosted_tool"])
def test_uncertain_billing_holds_and_freezes_other_requests(enabled, ledger, bad):
    c, headers, peer = enabled
    def change(d):
        u = d["usage"]
        if bad == "missing": del d["usage"]
        elif bad == "zero": u.update(output_tokens=0, total_tokens=240)
        elif bad == "tiny": u.update(input_tokens=1, total_tokens=66)
        elif bad == "tiny_output": u.update(output_tokens=1, total_tokens=241)
        elif bad == "total": u.update(total_tokens=304)
        elif bad == "over": u.update(output_tokens=agent.MAX_OUTPUT+1)
        elif bad == "negative": u["input_tokens"] = -1
        elif bad == "bool": u["input_tokens"] = True
        elif bad == "cache": u["input_tokens_details"] = {"cached_tokens": 999}
        elif bad == "unknown": u["new_billable_units"] = 1
        elif bad == "model": d["model"] += "-unreviewed"
        elif bad == "tier": d["service_tier"] = "priority"
        else: d["tool_usage"] = {"web_search": {"num_requests": 1}}
    peer.change = change
    for expected in [502, 503]:
        assert c.post(PATH, headers=headers, json={"query": "azure"}).status_code == expected
    assert len(peer.requests) == 1 and balance(ledger) == (123 + agent.CALL_MICRO_USD, 1)


def test_price_review_and_extra_input_stop_before_provider(enabled, ledger, monkeypatch):
    c, headers, peer = enabled
    for field in ("key", "model", "base_url", "notes", "active", "versionId"):
        assert c.post(PATH, headers=headers, json={"query":"azure", field:"outside"}).status_code == 422
    for day in (date(2000,1,1), agent.REVIEW_BEFORE):
        monkeypatch.setattr(agent, "today", lambda: day)
        r = c.post(PATH, headers=headers, json={"query":"azure"})
        assert r.status_code == 503 and r.json()["detail"] == "reading_agent_price_unreviewed"
    monkeypatch.setattr(agent, "today", lambda: agent.REVIEWED)
    monkeypatch.setattr(agent, "MODEL", "unknown-price")
    assert c.post(PATH, headers=headers, json={"query":"azure"}).status_code == 503
    assert not peer.requests and balance(ledger) == (123, 0)


def test_ledger_never_implicitly_created_or_reset_and_atomically_capped(ledger):
    with pytest.raises(budget.BudgetUnavailable):
        budget.reserve(1)
    assert not ledger.exists()
    start = budget.LIMIT_MICRO_USD - agent.CALL_MICRO_USD
    budget.initialize_project_budget(reconciled_prior_micro_usd=start)
    with pytest.raises(FileExistsError):
        budget.initialize_project_budget(reconciled_prior_micro_usd=0)
    def attempt(_):
        try:
            budget.reserve(agent.CALL_MICRO_USD)
            return 1
        except budget.BudgetUnavailable:
            return 0
    with ThreadPoolExecutor(max_workers=8) as pool:
        assert sum(pool.map(attempt, range(16))) == 1
    budget.confirm_usage()
    assert balance(ledger) == (budget.LIMIT_MICRO_USD, 0)
    with pytest.raises(budget.BudgetUnavailable):
        budget.reserve(1)


def test_os_account_budget_path_ignores_public_copy_home(tmp_path, monkeypatch):
    original = budget.project_ledger_path()
    for port in ("5251", "5252"):
        monkeypatch.setenv("HOME", str(tmp_path / port / "public-review-home"))
        assert budget.project_ledger_path() == original and not original.is_relative_to(tmp_path)


def test_ordinary_workbench_and_nonpublic_editions_never_get_agent(edition, tmp_path, monkeypatch):
    root, store, _, rows = edition
    key = "sk-proj-offline-fixture"
    with pytest.raises(ValueError, match="only for"):
        create_workbench_app(tmp_path / "other", start_worker=False, approved_reading_project_key=key)
    other = create_workbench_app(tmp_path / "other", start_worker=False)
    assert PATH not in {route.path for route in other.routes}
    with pytest.raises(ValueError, match="Unapproved public"):
        create_workbench_app(root, reading_stream_demo=True, start_worker=False, approved_reading_project_key=key)
    monkeypatch.setattr(agent, "APPROVED_PUBLISHERS", {r["url"]: r["publisher"] for r in rows})
    with store.connection() as db:
        db.execute("UPDATE source_document_versions_v2 SET privacy_scope='private' WHERE id=?", (rows[0]["versionId"],))
    with pytest.raises(ValueError, match="Unapproved public"):
        create_workbench_app(root, reading_stream_demo=True, start_worker=False, approved_reading_project_key=key)


@pytest.mark.parametrize("failure", ["foreign_tool", "extra", "malformed", "parallel", "overlong"])
def test_untrusted_tool_calls_never_dispatch_other_tools(enabled, failure):
    c, headers, peer = enabled
    def change(data):
        call = data["output"][-1]
        if failure == "foreign_tool": call["name"] = "note"
        elif failure == "parallel": data["output"].append(dict(call))
        elif failure == "extra": call["arguments"] = '{"query":"azure","referenceDate":"1999-01-01"}'
        elif failure == "overlong": call["arguments"] = json.dumps({"query": "a" * 513})
        else: call["arguments"] = "not-json"
    peer.change = change
    assert c.post(PATH, headers=headers, json={"query":"azure"}).status_code == 502
    assert len(peer.requests) == 1


def test_auth_rejects_before_any_reservation_on_enabled_route(enabled, ledger):
    c, headers, peer = enabled
    c.cookies.clear()
    assert c.post(PATH, headers=headers, json={"query":"azure"}).status_code == 403
    assert peer.requests == [] and balance(ledger) == (123, 0)


def test_transport_ignores_proxy_no_redirect_no_retry_and_never_reflects_error(enabled, ledger, monkeypatch):
    c, headers, _ = enabled
    # Exercise the real request serializer, TLS configuration and response/error path;
    # intercept the connection constructor itself, before a socket could be created.
    monkeypatch.setattr(agent, "post_responses", REAL_POST)
    monkeypatch.setenv("HTTPS_PROXY", "http://untrusted.invalid:1")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://untrusted.invalid/v1")
    connection = MagicMock()
    tls = MagicMock(return_value=connection)
    monkeypatch.setattr(agent, "HTTPSConnection", tls)
    r = connection.getresponse.return_value.__enter__.return_value
    r.status = 307
    reply = c.post(PATH, headers=headers, json={"query":"azure"})
    assert reply.status_code == 502 and reply.json() == {"detail":"reading_agent_unverified_response"}
    assert tls.call_count == 1 and tls.call_args.args == ("api.openai.com",)
    method, path, body, wire_headers = connection.request.call_args.args
    assert method == "POST" and path == "/v1/responses" and json.loads(body)["model"] == agent.MODEL
    assert wire_headers["Authorization"] == "Bearer sk-proj-offline-fixture"
    assert balance(ledger) == (123 + agent.CALL_MICRO_USD, 1)
    assert c.post(PATH, headers=headers, json={"query":"azure"}).status_code == 503
    assert tls.call_count == 1


def test_explicit_proxy_uses_connect_to_official_tls_origin(monkeypatch):
    from pydantic import SecretStr

    paths = agent.ssl.get_default_verify_paths()
    missing = paths._replace(openssl_cafile="/nonexistent-orbisarium-ca/cert.pem")
    monkeypatch.setattr(agent.ssl, "get_default_verify_paths", lambda: missing)
    connection = MagicMock()
    make_connection = MagicMock(return_value=connection)
    monkeypatch.setattr(agent, "HTTPSConnection", make_connection)
    response = connection.getresponse.return_value.__enter__.return_value
    response.status = 200
    response.read.return_value = b"{}"
    assert agent.post_responses(b"{}", SecretStr("sk-proj-offline-fixture"), connect_proxy_port=7892) == {}
    assert make_connection.call_args.args == ("127.0.0.1", 7892)
    connection.set_tunnel.assert_called_once_with("api.openai.com", 443)
    assert connection.request.call_args.args[:2] == ("POST", "/v1/responses")


def test_price_window_closes_between_turns(enabled, ledger, monkeypatch):
    c, headers, peer = enabled
    days = iter((agent.REVIEWED, agent.REVIEW_BEFORE))
    monkeypatch.setattr(agent, "today", lambda: next(days))
    assert c.post(PATH, headers=headers, json={"query":"azure"}).status_code == 503
    assert len(peer.requests) == 1 and balance(ledger) == (123 + agent.CALL_MICRO_USD, 0)
