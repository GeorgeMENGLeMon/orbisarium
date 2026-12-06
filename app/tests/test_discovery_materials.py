from __future__ import annotations

import json
from pathlib import Path

import pytest

from getinfo.workbench.ingest import Article
from getinfo.workbench.store import WorkbenchStore

PACKET = Path(__file__).resolve().parents[1] / "docs/context/ui-grounded-fixtures/model-v0.1/design-handoff/design-handoff.json"


def material():
    body = "Memory needs correction and provenance. " * 40
    return Article("https://example.org/memory", "Memory and context", body,
                   ("<article><p>" + body + "</p></article>").encode(), "text/html")


def test_material_reuses_workbench_versions_and_preserves_canonical_state(tmp_path):
    from getinfo.discovery.materials import WorkspaceResearch

    store = WorkbenchStore(tmp_path)
    research = WorkspaceResearch(store)
    research.seed(json.loads(PACKET.read_text()))
    with research.application() as app:
        before = app.canonical_state()
    first = research.save_material(material(), run_id="first")
    second = research.save_material(material(), run_id="again")
    assert first["documentVersionId"] == second["documentVersionId"]
    assert second["outcome"] == "duplicate"
    assert store.reader(first["eventId"])["body"] == material().body
    assert store.timeline()["total"] == 1
    with store.connection() as conn:
        assert conn.execute("SELECT count(*) FROM source_document_versions_v2").fetchone()[0] == 1
    with research.application() as app:
        assert app.canonical_state() == before
        retained = [m for m in app.journal.records("discovery_material") if m["runId"] == "again"]
        assert retained[0]["outcome"] == "duplicate"
        snapshot = app.get_entity_snapshot(first["object"]["id"])
        assert snapshot["ref"]["kind"] == "document"
        assert snapshot["currentFactRefs"] == []
        assert snapshot["workMetadata"] is None
        assert app.search_library("Memory")["groups"]["matches"]["total"] == 1
    text = research.read_material(first["documentVersionId"])
    assert text["publishedAt"] is None
    assert text["text"] == material().body
    evidence = research.quote_evidence(first["documentVersionId"], "Memory needs correction and provenance.")
    with research.application() as app:
        assert app.get_evidence(evidence["id"])["quote"] == evidence["quote"]
        assert app.resolve_source(evidence["provenance"]["/"][0])["representationHash"] == text["representationHash"]
        assert app.canonical_state() == before


def test_material_quote_and_reading_offsets_are_validated(tmp_path):
    from getinfo.discovery.materials import WorkspaceResearch

    research = WorkspaceResearch(WorkbenchStore(tmp_path))
    saved = research.save_material(material(), run_id="first")
    with pytest.raises(ValueError, match="quote"):
        research.quote_evidence(saved["documentVersionId"], "An invented finding not in this article")
    with pytest.raises(ValueError):
        research.read_material(saved["documentVersionId"], offset=-1)
    with pytest.raises(ValueError):
        research.read_material(saved["documentVersionId"], length=999999)


def test_changed_material_retains_old_version_and_produces_only_candidate_change(tmp_path):
    from getinfo.discovery.materials import WorkspaceResearch

    research = WorkspaceResearch(WorkbenchStore(tmp_path))
    original = material()
    a = research.save_material(original, run_id="first")
    original.payload += b"<p>Correction</p>"
    original.body += "\nCorrection"
    b = research.save_material(original, run_id="second")
    assert a["documentVersionId"] != b["documentVersionId"]
    assert research.read_material(a["documentVersionId"])["text"] != research.read_material(b["documentVersionId"])["text"]
    with research.application() as app:
        assert len(app.list_candidate_changes()) == 1
        assert app.get_signals() == []
        assert app.canonical_state()["assertion"] == []
