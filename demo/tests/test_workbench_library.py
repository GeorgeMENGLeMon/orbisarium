from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from getinfo.workbench.app import create_workbench_app
from getinfo.workbench.ingest import Article
from getinfo.workbench.store import WorkbenchStore


def record(id="atlas_person_one", **changes):
    return {
        "id": id, "name": "Person One", "kind": "researcher",
        "identity_url": "https://example.org/one", "topics": ["AI infra", "Sequence models"],
        "status": "deep_reviewed", "checked_on": "2026-09-24", "why": "Original directory text.",
        "channels": {"research": "https://example.org/blog", "x": None},
        "artifact": {"title": "A useful method", "url": "https://example.org/method", "type": "technical article", "review": "Author results, not independently reproduced."},
        "open_questions": "Verify current affiliation.", "auto_capture": "unverified", **changes,
    }


def test_import_backs_up_and_reuses_ids_without_collecting(tmp_path):
    store = WorkbenchStore(tmp_path)
    with store.connection() as conn:
        before = conn.execute("SELECT count(*) FROM entities").fetchone()[0]
    receipt = store.import_library(records=[record()])
    assert Path(receipt["backupPath"]).is_file()
    with sqlite3.connect(receipt["backupPath"]) as conn:
        assert conn.execute("SELECT count(*) FROM entities").fetchone()[0] == before
    assert len(receipt["added"]) == 1
    again = store.import_library(records=[record()])
    assert not again["added"]
    assert len(again["reused"]) == 1
    result = store.library(category="people")
    assert result["total"] == 1
    profile = store.target_profile(result["items"][0]["id"])
    assert profile["directory"]["reviewStatus"] == "deep_reviewed"
    assert profile["directory"]["autoCapture"] == "unverified"
    assert profile["activity"] == []
    assert profile["whyTracked"] == "Original directory text."
    assert profile["works"][0]["relation"] == "recommended_reading"
    assert profile["works"][0]["eventId"] is None
    with store.connection() as conn:
        assert conn.execute("SELECT count(*) FROM wb_jobs").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM sources").fetchone()[0] == 3


def test_identity_matching_requires_more_than_name_or_shared_url(tmp_path):
    store = WorkbenchStore(tmp_path)
    records = [record(), record("person_two", identity_url="https://example.org/two"),
               record("group_one", name="One Lab", kind="university_group"),
               record("parent_one", name="University One", kind="organization")]
    store.import_library(records=records)
    assert store.library()["total"] == 7  # Four objects plus three existing organizations.
    receipt = store.import_library(records=[record("alternate_record")])
    assert not receipt["added"]
    assert receipt["reused"][0]["entityId"] == "atlas_person_one"
    assert store.library()["total"] == 7
    # A stable ID cannot silently change to an unrelated identity.
    changed = store.import_library(records=[record(name="Different Person", identity_url="https://other.example/person")])
    assert changed["conflicts"]
    assert store.target_profile("atlas_person_one")["identity"]["name"] == "Person One"


@pytest.mark.parametrize("before_url,after_url", [(None, None), (None, "https://example.org/bob"), ("https://example.org/alice", None)])
def test_changed_name_without_positive_identity_match_preserves_directory(tmp_path, before_url, after_url):
    store = WorkbenchStore(tmp_path)
    store.import_library(records=[record(name="Alice", identity_url=before_url, channels={"x": "https://x.com/alice"})])
    before = store.target_profile("atlas_person_one")
    receipt = store.import_library(records=[record(name="Bob", identity_url=after_url, channels={"x": "https://x.com/bob"})])
    assert len(receipt["conflicts"]) == 1
    assert not receipt["added"] and not receipt["reused"]
    assert store.target_profile("atlas_person_one") == before


def test_concepts_only_normalize_format_and_support_both_paths(tmp_path):
    store = WorkbenchStore(tmp_path)
    store.import_library(records=[record(), record("person_two", name="Person Two", identity_url="https://example.org/two", topics=["  AI   INFRA ", "Inference Optimization"])])
    concepts = store.library(category="concepts")["items"]
    assert len(concepts) == 3
    infra = next(c for c in concepts if c["name"] == "AI infra")
    assert infra["targetCount"] == 2
    assert infra["basis"] == "directory_topic"
    assert store.library(concept=infra["id"])["total"] == 2
    assert store.library(category="works", concept=infra["id"])["total"] == 1
    assert store.target_profile("atlas_person_one")["concepts"][0]["id"] == infra["id"]


def test_works_match_available_body_and_reject_unsafe_links(tmp_path):
    store = WorkbenchStore(tmp_path)
    body = "A readable source with real details. " * 12
    saved = store.save_article(Article("https://example.org/method", "Local method", body, body.encode(), "text/html"))
    store.import_library(records=[record(channels={"x": "javascript:alert(1)", "research": "https://example.org/blog"}), record("unsafe", name="Unsafe", identity_url="javascript:alert(1)", artifact={"title": "Unsafe", "url": "javascript:alert(1)"})])
    works = store.library(category="works")["items"]
    assert len(works) == 1
    assert works[0]["eventId"] == saved["id"]
    profile = store.target_profile("unsafe")
    assert profile["identity"]["canonicalUrl"] is None
    assert profile["works"] == []
    assert all(c["url"].startswith("https://") for c in store.target_profile("atlas_person_one")["channels"])


def test_file_catalogue_import_is_complete_and_idempotent_with_synthetic_inputs(tmp_path):
    store = WorkbenchStore(tmp_path)
    # Exercise the same file adapter without publishing a private user's catalogue.
    repo = tmp_path / "catalogue"
    (repo / "config").mkdir(parents=True)
    atlas = repo / "docs/research/source-atlas"
    atlas.mkdir(parents=True)
    (repo / "config/people-registry.yaml").write_text(json.dumps({"people": [
        {"id": "course_person", "display_name": "Person Example", "handles": {}}
    ]}))
    (repo / "config/source-universe.yaml").write_text(json.dumps({"domains": [{"families": [
        {"id": "lab_radar_frontier_core", "title": "Synthetic directory",
         "seed_sources": [{"id": "src_course_lab", "name": "Lab Example", "url": "https://example.invalid/lab"}]}
    ]}]}))
    (atlas / "catalog.jsonl").write_text(json.dumps({
        "id": "course_seminar", "name": "Seminar Example", "kind": "seminar",
        "topics": ["Research methods"], "identity_url": "https://example.invalid/seminar",
        "artifact": {"title": "Fixture reading", "url": "https://example.invalid/reading", "type": "article"}
    }) + "\n")
    receipt = store.import_library(repo_root=repo)
    assert receipt["inputCount"] == 3
    assert not receipt["conflicts"]
    assert store.target_profile("course_person")["identity"]["kind"] == "person"
    assert store.target_profile("lab_course_lab")["identity"]["kind"] == "lab"
    assert store.target_profile("course_seminar")["identity"]["kind"] == "seminar"
    assert len(store.import_library(repo_root=repo)["added"]) == 0
    assert store.library(category="concepts")["total"] == 1
    assert store.library(category="works")["total"] == 1


def test_library_api_is_read_only_paginated_and_validates_filters(tmp_path):
    app = create_workbench_app(tmp_path, start_worker=False)
    app.state.workbench.import_library(records=[record()])
    with TestClient(app, base_url="http://127.0.0.1:5173") as client:
        page = client.get("/api/v1/workbench/library", params={"limit": 1}).json()
        assert len(page["items"]) == 1 and page["nextOffset"] == 1
        assert client.get("/api/v1/workbench/library", params={"category": "people", "q": "Person One"}).json()["total"] == 1
        assert client.get("/api/v1/workbench/library/concepts").json()["total"] == 2
        assert client.get("/api/v1/workbench/library/works").json()["total"] == 1
        assert client.get("/api/v1/workbench/library", params={"category": "invented"}).status_code == 422
        assert client.get("/api/v1/workbench/library", params={"offset": -1}).status_code == 422
        assert client.post("/api/v1/workbench/library", json={}).status_code == 403
