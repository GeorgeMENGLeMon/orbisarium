import hashlib
import json
from pathlib import Path

import pytest

from getinfo.workbench.store import WorkbenchStore


def packet_at(root):
    root.mkdir()
    texts = {
        "trail.md": "# Historical trail\n\nHistorical interpretation, not a verified result.\n\n[Source](source.md)\n",
        "source.md": "# Recovered source\n\nStored author-reported text, not a new capture.\n",
    }
    entries = []
    for index, (name, text) in enumerate(texts.items()):
        path = root / name
        path.write_text(text)
        entries.append({"id": "trail" if index == 0 else "source", "path": name,
                        "title": "Historical trail" if index == 0 else "Recovered source",
                        "kind": "historical_interpretation" if index == 0 else "recovered_source",
                        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                        "provenance": [{"record": "local-recovery-fixture", "path": name}]})
    value = {"schemaVersion": 1, "packetId": "test-recovery-v1", "privacyScope": "private",
             "entries": entries}
    (root / "manifest.json").write_text(json.dumps(value))
    return root / "manifest.json", value


def importer():
    from getinfo.workbench.recovered import import_recovery_packet
    return import_recovery_packet


def canonical_counts(store):
    with store.connection() as conn:
        return {table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                for table in ("entities", "dossier_questions", "dossier_claims", "entity_profile_claims_v2", "dossier_events")}


def test_recovery_previews_then_imports_private_reading_without_promoting_facts(tmp_path):
    manifest, _ = packet_at(tmp_path / "packet")
    store = WorkbenchStore(tmp_path / "workbench")
    before = canonical_counts(store)
    preview = importer()(store, manifest)
    assert preview["applied"] is False and store.timeline()["total"] == 0
    result = importer()(store, manifest, apply=True)
    assert result["applied"] is True and result["canonicalMutation"] is False
    assert canonical_counts(store) == before
    assert store.timeline()["total"] == 2
    for item in result["items"]:
        reader = store.reader(item["eventId"])
        assert reader["bodyStatus"] == "available"
        assert reader["origin"] == "historical_recovery"
        assert reader["analysis"] is None and reader["entities"] == []
        assert reader["publishedAt"] is None and reader["sourceUrl"] is None
        with store.connection() as conn:
            version = store.repository(conn).get_original(reader["versionId"])
            assert version.privacy_scope == "private"
            assert version.capture_method == "local_recovery_import"
            assert version.raw["recovery"]["inputSha256"] == item["inputSha256"]
            assert store.repository(conn).read_original_bytes(version.id) == (manifest.parent / item["path"]).read_bytes()
    trail, source = result["items"]
    assert f"?event={source['eventId']}" in store.reader(trail["eventId"])["body"]
    assert store.evidence(trail["eventId"])["claims"] == []


def test_recovery_is_idempotent_and_preserves_read_state_and_annotations(tmp_path):
    manifest, _ = packet_at(tmp_path / "packet")
    store = WorkbenchStore(tmp_path / "workbench")
    first = importer()(store, manifest, apply=True)
    id_ = first["items"][0]["eventId"]
    reader = store.reader(id_)
    from getinfo.workbench.store import annotation_blocks
    block_id, text = next((key, text) for key, text in annotation_blocks(reader["body"]).items()
                          if text.startswith("Historical interpretation"))
    note = store.create_annotation(id_, {"versionId": reader["versionId"], "bodyHash": reader["bodyHash"],
        "blockId": block_id, "startOffset": 0, "endOffset": 10, "quoteText": text[:10],
        "note": "Keep this limitation visible"})
    store.set_state(id_, {"saved": True, "position": 42, "versionId": first["items"][0]["versionId"]})
    second = importer()(store, manifest, apply=True)
    assert [i["versionId"] for i in first["items"]] == [i["versionId"] for i in second["items"]]
    assert all(i["outcome"] == "duplicate" for i in second["items"])
    assert store.timeline()["total"] == 2
    assert store.reader(id_)["state"]["saved"] and store.reader(id_)["state"]["position"] == 42
    assert store.annotations(id_)["active"] == [note]


@pytest.mark.parametrize("damage", ["hash", "escape", "symlink", "duplicate", "dangling_link", "public"])
def test_recovery_rejects_entire_packet_before_first_import(tmp_path, damage):
    manifest, value = packet_at(tmp_path / "packet")
    if damage == "hash":
        (manifest.parent / "source.md").write_text("Changed after review")
    elif damage == "escape":
        value["entries"][1]["path"] = "../outside.md"
    elif damage == "symlink":
        outside = tmp_path / "outside.md"
        outside.write_text("Private unrelated data")
        link = manifest.parent / "linked.md"
        link.symlink_to(outside)
        value["entries"][1]["path"] = "linked.md"
    elif damage == "duplicate":
        value["entries"][1]["id"] = "trail"
    elif damage == "dangling_link":
        path = manifest.parent / "trail.md"
        path.write_text(path.read_text()+"\n[Missing](absent.md)\n")
        value["entries"][0]["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    else:
        value["privacyScope"] = "public"
    manifest.write_text(json.dumps(value))
    store = WorkbenchStore(tmp_path / "workbench")
    with pytest.raises(ValueError):
        importer()(store, manifest, apply=True)
    assert store.timeline()["total"] == 0


def test_recovered_private_source_cannot_enter_investigator_material_tools(tmp_path):
    from getinfo.discovery.materials import WorkspaceResearch
    manifest, _ = packet_at(tmp_path / "packet")
    store = WorkbenchStore(tmp_path / "workbench")
    with WorkspaceResearch(store).application():
        pass
    result = importer()(store, manifest, apply=True)
    with pytest.raises(PermissionError, match="public"):
        WorkspaceResearch(store).read_material(result["items"][0]["versionId"])


def test_same_packet_id_cannot_silently_rewrite_a_recovered_version(tmp_path):
    manifest, value = packet_at(tmp_path / "packet")
    store = WorkbenchStore(tmp_path / "workbench")
    first = importer()(store, manifest, apply=True)
    path = manifest.parent / "trail.md"
    path.write_text(path.read_text()+"\nAn amended historical interpretation.\n")
    value["entries"][0]["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    manifest.write_text(json.dumps(value))
    with pytest.raises(ValueError, match="packet"):
        importer()(store, manifest, apply=True)
    assert store.reader(first["items"][0]["eventId"])["versionId"] == first["items"][0]["versionId"]


def test_changing_all_entry_ids_cannot_reset_an_existing_packet_identity(tmp_path):
    manifest, value = packet_at(tmp_path / "packet")
    store = WorkbenchStore(tmp_path / "workbench")
    importer()(store, manifest, apply=True)
    for entry in value["entries"]:
        entry["id"] += "-amended"
    manifest.write_text(json.dumps(value))
    with pytest.raises(ValueError, match="packet"):
        importer()(store, manifest, apply=True)
    assert store.timeline()["total"] == 2


def test_historical_recovery_cannot_be_mislabeled_as_public(tmp_path):
    from getinfo.workbench.ingest import Article
    store = WorkbenchStore(tmp_path / "workbench")
    with pytest.raises(ValueError, match="private"):
        store.save_article(Article("getinformation://recovery/unsafe/one", "Private recovered content",
                            "Private reading", b"Private reading", "text/plain"), origin="historical_recovery")
    assert store.timeline()["total"] == 0


def test_nested_source_links_normalize_only_inside_allowlisted_packet(tmp_path):
    manifest, value = packet_at(tmp_path / "packet")
    nested = manifest.parent / "evidence/source.md"
    nested.parent.mkdir()
    text = "# Original source\n\n[Back to trail](../trail.md)\n"
    nested.write_text(text)
    value["entries"][1].update(path="evidence/source.md", sha256=hashlib.sha256(text.encode()).hexdigest())
    trail = manifest.parent / "trail.md"
    trail.write_text(trail.read_text().replace("(source.md)", "(evidence/source.md)"))
    value["entries"][0]["sha256"] = hashlib.sha256(trail.read_bytes()).hexdigest()
    manifest.write_text(json.dumps(value))
    store = WorkbenchStore(tmp_path / "workbench")
    result = importer()(store, manifest, apply=True)
    trail, source = result["items"]
    assert f"?event={trail['eventId']}" in store.reader(source["eventId"])["body"]


def test_explicit_missing_historical_attachment_is_inert_and_reported(tmp_path):
    manifest, value = packet_at(tmp_path / "packet")
    path = manifest.parent / "source.md"
    link = "/opt/historical/missing-receipt.json"
    path.write_text(path.read_text()+f"\n[Old receipt]({link})\n")
    value["entries"][1].update(sha256=hashlib.sha256(path.read_bytes()).hexdigest(), unresolvedLinks=[link])
    manifest.write_text(json.dumps(value))
    store = WorkbenchStore(tmp_path / "workbench")
    result = importer()(store, manifest, apply=True)
    source = result["items"][1]
    assert source["unresolvedLinks"] == [link]
    body = store.reader(source["eventId"])["body"]
    assert "historical attachment unavailable" in body and link in body
    assert f"]({link})" not in body
