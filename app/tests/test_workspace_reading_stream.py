"""Tests for Step 1: Read-only personal workspace projection, overlay isolation, Source Atlas, and privacy guard."""
from __future__ import annotations

import hashlib
from pathlib import Path
from unittest.mock import MagicMock

from fastapi.testclient import TestClient
import pytest

from getinfo.workbench.demo_launcher import create_workspace_app
from getinfo.workbench.ingest import Article
from getinfo.workbench.store import WorkbenchStore, annotation_blocks
from getinfo.workbench.workspace_reading_stream import (
    PREFIX,
    PROTECTED_PERSONAL_DIR,
    SOURCE_ATLAS_DIR,
    assert_safe_overlay_root,
)


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _seed_personal_source(source_root: Path) -> dict[str, str]:
    """Create a realistic personal workspace DB (mimicking lean-v01/state) with public + private items."""
    store = WorkbenchStore(source_root)
    public_body = (
        "Researchers introduced a compact memory architecture for robotics deployments.\n\n"
        "## Benchmark boundaries\n\n"
        "However, the paper does not benchmark identical runs across CPU architectures.\n"
    )
    pub = store.save_article(
        Article(
            url="https://example.org/blog/compact-memory",
            title="Compact Memory Architecture for Robotics",
            body=public_body,
            payload=public_body.encode("utf-8"),
            content_type="text/markdown",
            author="Jane Researcher",
            published_at="2026-10-12",
            source_label="Anthropic Research",
        ),
        origin="refresh",
        privacy_scope="public",
    )
    priv_body = (
        "Private historical recovery dossier containing local notes and evaluation traces.\n\n"
        "## Local hypothesis\n\n"
        "This recovery note must never leave the local machine.\n"
    )
    priv = store.save_article(
        Article(
            url="https://local.invalid/recovery/private-canary-01",
            title="Historical recovery / Private local canary",
            body=priv_body,
            payload=priv_body.encode("utf-8"),
            content_type="text/markdown",
            author=None,
            published_at="2026-10-10",
            source_label="Historical recovery / Private local",
        ),
        origin="historical_recovery",
        privacy_scope="private",
    )
    # Add one existing read-only annotation on the public article
    reader = store.reader(pub["id"])
    blocks = annotation_blocks(reader["body"])
    first_block_id, first_block_text = next(iter(blocks.items()))
    quote = first_block_text[:24]
    store.create_annotation(
        pub["id"],
        {
            "versionId": reader["versionId"],
            "bodyHash": reader["bodyHash"],
            "blockId": first_block_id,
            "startOffset": 0,
            "endOffset": len(quote.encode("utf-16-le")) // 2,
            "quoteText": quote,
            "note": "Existing source archive annotation",
        },
    )
    # Link public event to org_anthropic in event_entities
    with store.connection() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO event_entities(event_id, entity_id, role, confidence) VALUES(?, 'org_anthropic', 'official_source', 1.0)",
            (pub["id"],),
        )
    return {
        "publicId": pub["id"],
        "publicVersionId": reader["versionId"],
        "privateId": priv["id"],
        "privateVersionId": store.reader(priv["id"])["versionId"],
    }


def _headers(client: TestClient) -> dict[str, str]:
    token = client.get("/api/v1/workbench/session").json()["token"]
    return {
        "Origin": "http://127.0.0.1",
        "X-Workbench-Token": token,
    }


def test_overlay_guardrail_blocks_source_and_protected_dirs(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    with pytest.raises(ValueError, match="strictly outside"):
        assert_safe_overlay_root(source, source)
    with pytest.raises(ValueError, match="strictly outside"):
        assert_safe_overlay_root(source / "sub", source)
    with pytest.raises(ValueError, match="protected personal archive"):
        assert_safe_overlay_root(PROTECTED_PERSONAL_DIR / "overlay", source)


def test_readonly_projection_never_mutates_source_db_and_enforces_409(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ORBISARIUM_AGENT_ID", raising=False)
    source_root = tmp_path / "personal-source"
    overlay_root = tmp_path / "orbisarium-overlay"
    ids = _seed_personal_source(source_root)
    source_db = source_root / "data/runtime.sqlite"
    before_sha = _sha256_file(source_db)
    before_files = sorted(str(p.relative_to(source_root)) for p in source_root.rglob("*"))

    app = create_workspace_app(
        source_root,
        overlay_root,
        env_path=tmp_path / "missing.env",
        external_runtime=None,
    )
    with TestClient(app, base_url="http://127.0.0.1") as client:
        hdrs = _headers(client)

        # 1. Reading stream loads real items + 9 Source Atlas dossiers with zero API key
        stream_res = client.get(PREFIX)
        assert stream_res.status_code == 200
        stream_data = stream_res.json()
        assert stream_data["workspace"]["mode"] == "workspace"
        assert stream_data["workspace"]["readOnlySource"] is True
        assert stream_data["workspace"]["privateItems"] == 1
        assert stream_data["workspace"]["sourceAtlasCount"] == 100
        assert stream_data["workspace"]["sourceAtlasNotesCount"] == 11
        assert stream_data["assistedSearchAvailable"] is False
        assert stream_data["defaultAgentModel"] == "local"

        by_id = {it["id"]: it for it in stream_data["items"]}
        assert ids["publicId"] in by_id
        assert ids["privateId"] in by_id
        assert by_id[ids["privateId"]]["privacyScope"] == "private"
        assert "atlas-note-steph-ango" in by_id
        assert "atlas-note-song-han" in by_id
        assert "atlas-note-yang-gao" in by_id

        # 2. Item detail endpoint enforces exact version check (409 on mismatch)
        ok_item = client.get(f"{PREFIX}/items/{ids['publicId']}", params={"version": ids["publicVersionId"]})
        assert ok_item.status_code == 200
        assert ok_item.json()["sectionsLoaded"] is True
        bad_item = client.get(f"{PREFIX}/items/{ids['publicId']}", params={"version": "stale-version-id"})
        assert bad_item.status_code == 409

        # 3. Stale action returns 409; valid action persists in overlay
        stale_act = client.post(
            PREFIX + "/actions",
            json={"type": "save", "itemId": ids["publicId"], "versionId": "stale-version", "value": True},
            headers=hdrs,
        )
        assert stale_act.status_code == 409
        good_act = client.post(
            PREFIX + "/actions",
            json={"type": "save", "itemId": ids["publicId"], "versionId": ids["publicVersionId"], "value": True},
            headers=hdrs,
        )
        assert good_act.status_code == 200
        assert ids["publicId"] in good_act.json()["state"]["savedIds"]

        # 4. Highlights project existing source_root annotation AND save new overlay highlights with UTF-16 & 409 checks
        listed = client.post(
            PREFIX + "/highlights",
            json={"op": "list", "itemId": ids["publicId"], "versionId": ids["publicVersionId"]},
            headers=hdrs,
        )
        assert listed.status_code == 200
        assert any(h.get("readOnly") and h["note"] == "Existing source archive annotation" for h in listed.json())

        sec1 = ok_item.json()["sections"][0]
        first_line_id, first_line_text = next(iter(annotation_blocks(sec1["body"]).items()))
        quote = "compact memory"
        start_idx = first_line_text.index(quote)
        start_u16 = len(first_line_text[:start_idx].encode("utf-16-le")) // 2
        end_u16 = start_u16 + len(quote.encode("utf-16-le")) // 2
        block_hash = hashlib.sha256(first_line_text.encode("utf-8")).hexdigest()

        # Bad blockHash -> 409
        bad_hl = client.post(
            PREFIX + "/highlights",
            json={
                "op": "create",
                "itemId": ids["publicId"],
                "versionId": ids["publicVersionId"],
                "sectionId": sec1["id"],
                "blockId": first_line_id,
                "blockHash": "0" * 64,
                "startOffset": start_u16,
                "endOffset": end_u16,
                "quoteText": quote,
            },
            headers=hdrs,
        )
        assert bad_hl.status_code == 409

        # Valid UTF-16 highlight -> saved in overlay
        created_hl = client.post(
            PREFIX + "/highlights",
            json={
                "op": "create",
                "itemId": ids["publicId"],
                "versionId": ids["publicVersionId"],
                "sectionId": sec1["id"],
                "blockId": first_line_id,
                "blockHash": block_hash,
                "startOffset": start_u16,
                "endOffset": end_u16,
                "quoteText": quote,
            },
            headers=hdrs,
        )
        assert created_hl.status_code == 200
        overlay_hl = next(h for h in created_hl.json() if not h.get("readOnly"))
        assert overlay_hl["quoteText"] == quote

        # 5. Library includes 100 Source Atlas objects + linked notes with honest autoCapture=unverified
        lib = client.get(PREFIX + "/library").json()
        all_profiles = {p["id"]: p for p in [*lib["profiles"], *lib["candidates"]]}
        assert len(all_profiles) >= 100
        assert all_profiles["person_steph_ango"]["linkedNoteItemId"] == "atlas-note-steph-ango"
        assert all_profiles["atlas_person_song_han"]["linkedNoteItemId"] == "atlas-note-song-han"
        assert all_profiles["person_yang_gao"]["linkedNoteItemId"] == "atlas-note-yang-gao"
        assert all_profiles["atlas_person_tri_dao"]["autoCapture"] == "unverified"

        # 6. Entity graph includes grounded event_entities + Source Atlas note edges + missingChannels
        graph = client.get(PREFIX + "/entity-graph", params={"center": "org_anthropic"}).json()
        node_ids = {n["id"] for n in graph["nodes"]}
        assert "org_anthropic" in node_ids
        assert ids["publicId"] in node_ids
        assert "atlas-note-steph-ango" in node_ids
        assert any(
            e["source"] == "org_anthropic" and e["target"] == ids["publicId"] and e["epistemic"] == "supported"
            for e in graph["edges"]
        )

    # HARD INVARIANT: source_root DB bytes and file tree are 100% untouched
    assert _sha256_file(source_db) == before_sha
    after_files = sorted(str(p.relative_to(source_root)) for p in source_root.rglob("*"))
    assert after_files == before_files


def test_private_items_hard_blocked_from_external_model_but_searchable_offline(tmp_path: Path) -> None:
    source_root = tmp_path / "personal-source"
    overlay_root = tmp_path / "orbisarium-overlay"
    ids = _seed_personal_source(source_root)

    fake_runtime = MagicMock()
    fake_runtime.agent_id = "agent_test_mock"
    fake_runtime.run_prompt.side_effect = AssertionError("External model must NEVER be called for private items")

    app = create_workspace_app(source_root, overlay_root, external_runtime=fake_runtime)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        hdrs = _headers(client)

        # Offline local search & outline work on private items
        search = client.post(PREFIX + "/tools/search", json={"query": "private canary"}, headers=hdrs)
        assert search.status_code == 200
        assert any(c["itemId"] == ids["privateId"] for c in search.json()["candidates"])

        outline = client.post(
            PREFIX + "/tools/article",
            json={"query": "大纲", "active": {"itemId": ids["privateId"], "versionId": ids["privateVersionId"]}},
            headers=hdrs,
        )
        assert outline.status_code == 200
        assert outline.json()["status"] == "outline"

        # External /tools/converse & /tools/answer hard-blocked (HTTP 403) before budget or API call
        converse = client.post(
            PREFIX + "/tools/converse",
            json={
                "query": "总结这篇文章",
                "active": {"itemId": ids["privateId"], "versionId": ids["privateVersionId"]},
                "history": [],
                "model": "ion-sol",
            },
            headers=hdrs,
        )
        assert converse.status_code == 403
        assert converse.json()["detail"] == "private_source_external_blocked"

        answer = client.post(
            PREFIX + "/tools/answer",
            json={
                "query": "根据原文回答核心内容",
                "active": {"itemId": ids["privateId"], "versionId": ids["privateVersionId"]},
                "model": "ion-sol",
            },
            headers=hdrs,
        )
        assert answer.status_code == 403
        assert answer.json()["detail"] == "private_source_external_blocked"

        # Confirm zero model calls & zero budget spent
        assert fake_runtime.run_prompt.call_count == 0
        budget = client.get(PREFIX + "/tools/catalog").json()["budget"]
        assert budget["calls"] == 0
        assert budget["spentUsd"] == 0.0


def test_manual_preset_refresh_deduplicates_and_writes_only_to_overlay(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ORBISARIUM_AGENT_ID", raising=False)
    source_root = tmp_path / "personal-source"
    overlay_root = tmp_path / "orbisarium-overlay"
    _seed_personal_source(source_root)
    source_db = source_root / "data/runtime.sqlite"
    before_sha = _sha256_file(source_db)

    def mock_discover(preset, session):
        return [
            # Already exists in read-only source_root -> must be skipped
            {"url": "https://example.org/blog/compact-memory", "title": "Compact Memory", "published_at": "2026-10-12"},
            # Brand new public post -> must be fetched into overlay
            {"url": "https://lilianweng.github.io/posts/2026-12-01-evals/", "title": "Reliable Agent Evals", "published_at": "2026-12-01"},
        ]

    def mock_article(url: str) -> Article:
        body = "Evaluations require versioned evidence and clear failure modes.\n\n## Design\n\nSeparate harness from model."
        return Article(
            url=url,
            title="Reliable Agent Evals",
            body=body,
            payload=body.encode("utf-8"),
            content_type="text/markdown",
            author="Lilian Weng",
            published_at="2026-12-01",
            source_label="Lilian Weng: Lil'Log",
        )

    app = create_workspace_app(
        source_root,
        overlay_root,
        env_path=tmp_path / "missing.env",
        external_runtime=None,
        atlas_dir=SOURCE_ATLAS_DIR,
        preset_discoverer=mock_discover,
        article_fetcher=mock_article,
    )
    with TestClient(app, base_url="http://127.0.0.1") as client:
        hdrs = _headers(client)
        presets = client.get(PREFIX + "/sources/presets").json()["presets"]
        assert any(p["id"] == "lilian-weng" for p in presets)

        res = client.post(
            PREFIX + "/sources/refresh",
            json={"presetId": "lilian-weng", "maxArticles": 3},
            headers=hdrs,
        )
        assert res.status_code == 200
        receipt = res.json()
        assert receipt["status"] == "updated"
        assert receipt["fetchedCount"] == 1
        assert receipt["skippedExistingCount"] == 1
        assert len(receipt["newItemIds"]) == 1

        # Second manual refresh is idempotent (0 new, 2 skipped)
        res2 = client.post(
            PREFIX + "/sources/refresh",
            json={"presetId": "lilian-weng", "maxArticles": 3},
            headers=hdrs,
        )
        assert res2.status_code == 200
        assert res2.json()["status"] == "unchanged"
        assert res2.json()["fetchedCount"] == 0
        assert res2.json()["skippedExistingCount"] == 2

        # New article is immediately searchable and readable in Reading Stream
        stream_items = {it["id"]: it for it in client.get(PREFIX).json()["items"]}
        new_id = receipt["newItemIds"][0]
        assert new_id in stream_items
        assert stream_items[new_id]["title"] == "Reliable Agent Evals"

    # Source DB remains 100% untouched
    assert _sha256_file(source_db) == before_sha
