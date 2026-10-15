from __future__ import annotations

import json
from pathlib import Path

import pytest

from getinfo.workbench.ingest import Article
from getinfo.workbench.store import WorkbenchStore

PACKET = Path(__file__).resolve().parents[1] / "docs/context/ui-grounded-fixtures/model-v0.1/design-handoff/design-handoff.json"


def jobs_at(path):
    from getinfo.discovery.investigations import Investigations
    return Investigations(WorkbenchStore(path))


def test_handoff_reuses_saved_draft_without_starting_or_mutating_a_run(tmp_path):
    jobs = jobs_at(tmp_path)
    jobs.research.seed(json.loads(PACKET.read_text()))
    task = jobs.enqueue("Investigate memory provenance")
    with jobs.research.application() as app:
        ref = app.get_entity_snapshot("fixture_concept_react")["ref"]
        draft = app.store_analysis(task["id"], "Saved interpretation, not a proven finding",
                                   [ref], ["fixture_evidence_react_method"], [])
    jobs.store.update_job(task["id"], "success", [])
    before = jobs.result(task["id"])
    text = jobs.handoff(task["id"])
    assert draft["id"] in text and task["id"] in text
    assert "Saved interpretation" in text
    assert "fixture_evidence_react_method" in text
    assert "not a verified" in text
    assert jobs.result(task["id"]) == before
    assert len(jobs.store.jobs()) == 1


def test_handoff_requires_a_persisted_draft(tmp_path):
    jobs = jobs_at(tmp_path)
    task = jobs.enqueue("Investigate memory provenance")
    with pytest.raises(ValueError, match="No saved research draft"):
        jobs.handoff(task["id"])


def test_investigation_dedup_and_restart_keep_independent_goal(tmp_path):
    jobs = jobs_at(tmp_path)
    first = jobs.enqueue("Investigate Agent Memory correction")
    assert jobs.enqueue("Investigate Agent Memory correction")["id"] == first["id"]
    with pytest.raises(ValueError, match="active"):
        jobs.enqueue("Different research task")
    jobs.store.recover_jobs()
    restarted = jobs_at(tmp_path)
    assert restarted.get(first["id"])["status"] == "interrupted"
    next_run = restarted.enqueue("Continue the previous investigation", previous_run_id=first["id"])
    assert next_run["id"] != first["id"]
    assert restarted.context(next_run["id"])["previousRun"]["id"] == first["id"]
    assert restarted.context(next_run["id"])["question"] == "Continue the previous investigation"
    assert restarted.context(next_run["id"])["windowDays"] == 30


def test_cancelled_queued_job_cannot_execute_tools(tmp_path):
    from getinfo.discovery.investigations import InvestigationTools

    jobs = jobs_at(tmp_path)
    task = jobs.enqueue("Investigate memory")
    jobs.cancel(task["id"])
    with pytest.raises(InterruptedError):
        InvestigationTools(jobs, task["id"]).invoke("get_investigation_context", {})


def test_recovery_after_empty_interruption_retains_nearest_ancestor_draft(tmp_path):
    jobs = jobs_at(tmp_path)
    jobs.research.seed(json.loads(PACKET.read_text()))
    first = jobs.enqueue("Investigate memory provenance")
    with jobs.research.application() as app:
        ref = app.get_entity_snapshot("fixture_concept_react")["ref"]
        draft = app.store_analysis(first["id"], "Retained useful prior analysis", [ref], ["fixture_evidence_react_method"], [])
    jobs.store.update_job(first["id"], "success", [])
    interrupted = jobs.enqueue("Continue the prior findings", previous_run_id=first["id"])
    jobs.cancel(interrupted["id"])
    recovered = jobs.enqueue("Resume after the interruption", previous_run_id=interrupted["id"])
    context = jobs.context(recovered["id"])
    assert context["previousRun"]["id"] == interrupted["id"]
    assert context["continuity"]["lastSavedRun"]["id"] == first["id"]
    assert context["continuity"]["lastSavedRun"]["latestDraft"]["id"] == draft["id"]


def test_tools_share_provenance_reject_canonical_writes_and_forged_citations(tmp_path):
    from getinfo.discovery.investigations import InvestigationTools

    jobs = jobs_at(tmp_path)
    jobs.research.seed(json.loads(PACKET.read_text()))
    with jobs.research.application() as app:
        before = app.canonical_state()
    task = jobs.enqueue("Investigate memory")
    jobs.store.update_job(task["id"], "running", [])
    def capture(url):
        text = "Memory correction needs retained provenance. " * 20
        return Article(url, "Memory correction", text, ("<article>"+text+"</article>").encode(), "text/html")
    tools = InvestigationTools(jobs, task["id"], capture=capture)
    with pytest.raises(PermissionError):
        tools.invoke("execute_sql", {"sql": "DELETE FROM entities"})
    with pytest.raises(PermissionError):
        tools.invoke("commit_proposal", {"approved": True})
    captured = tools.invoke("capture_public_source", {"url": "https://example.org/memory"})
    assert captured["canonicalMutation"] is False
    evidence = tools.invoke("quote_source_evidence", {"version_id": captured["documentVersionId"],
                              "quote": "Memory correction needs retained provenance."})
    draft = {"text": "Could provenance improve memory correction?", "objectRefs": [captured["object"]],
             "evidenceIds": [evidence["id"]], "sourceRefs": captured["sourceRefs"],
             "rationale": "Candidate mechanism, not established effectiveness.",
             "falsification": "A controlled comparison fails to reduce stale-memory errors."}
    # A fresh transport wrapper must recover the same accessed-reference ledger.
    tools = InvestigationTools(jobs, task["id"], capture=capture)
    proposal = tools.invoke("propose_research_connection", {"draft": draft})
    assert proposal["state"] == "pending_approval"
    decision = jobs.decide(proposal["id"], decision="approve", review_hash=__import__("getinfo.application.permissions", fromlist=["digest"]).digest(proposal))
    assert decision["state"] == "kept_as_candidate"
    assert decision["canonicalMutation"] is False
    with pytest.raises(ValueError):
        jobs.decide(proposal["id"], decision="approve", review_hash="0"*64)
    draft["evidenceIds"] = ["invented_evidence"]
    with pytest.raises(PermissionError):
        tools.invoke("propose_research_connection", {"draft": draft})
    with jobs.research.application() as app:
        assert app.canonical_state() == before


def test_budget_blocks_more_calls_and_public_capture_rejects_private_url(tmp_path):
    from getinfo.discovery.investigations import InvestigationTools

    jobs = jobs_at(tmp_path)
    task = jobs.enqueue("Investigate memory")
    jobs.store.update_job(task["id"], "running", [])
    tools = InvestigationTools(jobs, task["id"], max_calls=2)
    with pytest.raises(ValueError):
        tools.invoke("capture_public_source", {"url": "http://127.0.0.1/private"})
    tools.invoke("get_investigation_context", {})
    with pytest.raises(PermissionError, match="budget"):
        tools.invoke("get_investigation_context", {})


def test_investigator_cannot_read_private_original_via_foundation_shortcut(tmp_path):
    from getinfo.discovery.investigations import InvestigationTools
    from getinfo.source_documents.versioning import CapturedPage

    jobs = jobs_at(tmp_path)
    task = jobs.enqueue("Inspect public source material")
    jobs.store.update_job(task["id"], "running", [])
    with jobs.research.application() as app:
        version = app.slice.documents.store_capture(CapturedPage(
            "https://example.org/private", "Private record", b"private body must not reach the model",
            "text/plain", "private", "private", "test", None, None, "2026-10-15T00:00:00Z", {}))
    tools = InvestigationTools(jobs, task["id"])
    with pytest.raises(PermissionError):
        tools.invoke("get_document_version", {"version_id": version.id})
    assert "get_document_version" not in {t["name"] for t in tools.inventory()}
    assert "private body must not reach the model" not in json.dumps(jobs.audit(task["id"]).calls)


def test_proposal_and_run_link_rollback_together_when_state_write_fails(tmp_path, monkeypatch):
    from getinfo.discovery.investigations import InvestigationTools
    from getinfo.research_slice.journal import Journal

    jobs = jobs_at(tmp_path)
    jobs.research.seed(json.loads(PACKET.read_text()))
    task = jobs.enqueue("Investigate source-bounded connections")
    jobs.store.update_job(task["id"], "running", [])
    tools = InvestigationTools(jobs, task["id"])
    ref = tools.invoke("get_entity_snapshot", {"entity_id": "fixture_concept_react"})["ref"]
    evidence = tools.invoke("get_evidence", {"evidence_id": "fixture_evidence_react_method"})
    draft = {"text": "Does this mechanism transfer?", "objectRefs": [ref], "evidenceIds": [evidence["id"]],
             "sourceRefs": [], "rationale": "Unresolved transfer, not confirmed effect.",
             "falsification": "The proposed control fails to improve matched-budget performance."}
    original = Journal.append
    faulted = False
    def interrupt(self, kind, key, value):
        nonlocal faulted
        if kind == "discovery_event" and value.get("type") == "tool_state" and not faulted:
            faulted = True
            raise RuntimeError("Simulated interruption before state persistence")
        return original(self, kind, key, value)
    monkeypatch.setattr(Journal, "append", interrupt)
    with pytest.raises(RuntimeError):
        tools.invoke("propose_research_connection", {"draft": draft})
    with jobs.research.application() as app:
        assert app.journal.records("app_proposal") == []
    assert jobs.result(task["id"])["proposals"] == []
    created = tools.invoke("propose_research_connection", {"draft": draft})
    assert [p["id"] for p in jobs.result(task["id"])["proposals"]] == [created["id"]]


def test_concurrent_runtime_and_tool_receipts_do_not_lose_writes(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    jobs = jobs_at(tmp_path)
    task = jobs.enqueue("Investigate concurrent provenance receipts")
    barrier = Barrier(8)
    def record(index):
        barrier.wait(timeout=5)
        for sequence in range(3):
            jobs.event(task["id"], "concurrency_probe", {"index": index, "sequence": sequence})
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(record, range(8)))
    records = [e for e in jobs.events(task["id"]) if e["type"] == "concurrency_probe"]
    assert len(records) == 24


def test_status_reads_do_not_reserve_a_writer_or_block_cancellation_polling(tmp_path):
    jobs = jobs_at(tmp_path)
    task = jobs.enqueue("Investigate without blocking status reads")
    jobs.event(task["id"], "initialized", {})
    with jobs.store.connection() as writer:
        writer.execute("BEGIN IMMEDIATE")
        assert jobs.cancelled(task["id"]) is False
        assert jobs.result(task["id"])["id"] == task["id"]
