import copy

import pytest

from getinfo.discovery.materials import WorkspaceResearch
from getinfo.workbench.store import WorkbenchStore


def test_journal_lookup_filters_before_loading_unrelated_audit_payloads(tmp_path):
    workspace = WorkspaceResearch(WorkbenchStore(tmp_path))
    with workspace.application() as app:
        app.journal.append("discovery_event", "large-audit", {"value": "x" * 100_000})
        app.journal.append("evidence", "one", {"id": "one", "quote": "Historical source quotation"})
        app.journal.append("evidence", "two", {"id": "two", "quote": "Another source quotation"})
        statements = []
        app.journal.connection.set_trace_callback(statements.append)
        assert app.journal.get("evidence", "two")["quote"] == "Another source quotation"
        reads = [s for s in statements if "FROM dossier_events" in s]
        assert reads and all("event_type" in s and "$.key" in s for s in reads)


def test_journal_collection_reads_only_requested_kind_in_original_order(tmp_path):
    workspace = WorkspaceResearch(WorkbenchStore(tmp_path))
    with workspace.application() as app:
        app.journal.append("assertion", "revision-1", {"id": "fact", "revision": 1, "state": "corrected"})
        app.journal.append("discovery_event", "audit", {"value": "x" * 100_000})
        app.journal.append("assertion", "revision-2", {"id": "fact", "revision": 2, "state": "supported"})
        statements = []
        app.journal.connection.set_trace_callback(statements.append)
        records = app.journal.records("assertion")
        assert [r["revision"] for r in records] == [1, 2]
        reads = [s for s in statements if "FROM dossier_events" in s]
        assert reads and all("event_type" in s for s in reads)
        records[0]["state"] = "mutated client copy"
        assert app.journal.records("assertion")[0]["state"] == "corrected"


def test_journal_immutable_conflict_and_rollback_still_preserve_history(tmp_path):
    workspace = WorkspaceResearch(WorkbenchStore(tmp_path))
    with workspace.application() as app:
        saved = {"id": "one", "quote": "Original source statement"}
        app.journal.append("evidence", "one", saved)
        returned = app.journal.get("evidence", "one")
        returned["quote"] = "Changed"
        assert app.journal.get("evidence", "one") == saved
        with pytest.raises(ValueError, match="immutable"):
            app.journal.append("evidence", "one", returned)
        before = copy.deepcopy(app.journal.records("evidence"))
        with pytest.raises(RuntimeError), app.journal.atomic():
            app.journal.append("evidence", "two", {"id": "two"})
            raise RuntimeError("Interrupted write")
        assert app.journal.records("evidence") == before
        assert app.journal.get("evidence", "absent") is None
