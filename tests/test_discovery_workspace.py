from __future__ import annotations

import hashlib
import sqlite3

import pytest

from getinfo.workbench.ingest import Article
from getinfo.workbench.store import WorkbenchStore


def original_store(path):
    store = WorkbenchStore(path)
    article = Article("https://example.org/memory", "Memory article", "Evidence. " * 60,
                      b"<article>Public original</article>", "text/html")
    item = store.save_article(article)
    reader = store.reader(item["id"])
    store.set_state(item["id"], {"saved": True, "position": 123,
                                "versionId": reader["versionId"]})
    (path / "auth.json").write_text("DO NOT COPY")
    return store, item["id"]


def test_backup_restores_exact_documents_and_reading_state_without_credentials(tmp_path):
    from getinfo.discovery.workspace import clone_workspace

    source, event_id = original_store(tmp_path / "source")
    before = hashlib.sha256(source.db.read_bytes()).hexdigest()
    receipt = clone_workspace(source.root, tmp_path / "pilot")
    restored = WorkbenchStore(tmp_path / "pilot")
    assert restored.reader(event_id)["body"] == "Evidence. " * 60
    assert restored.reader(event_id)["state"]["saved"] is True
    assert restored.reader(event_id)["state"]["position"] == 123
    assert receipt["integrity"] == "ok"
    assert receipt["verifiedObjects"] == 2
    assert receipt["sourceDatabaseUnchanged"] is True
    assert hashlib.sha256(source.db.read_bytes()).hexdigest() == before
    assert not (restored.root / "auth.json").exists()
    assert receipt["independentRetentionProof"] is False
    with pytest.raises(FileExistsError):
        clone_workspace(source.root, restored.root)


def test_backup_refuses_corrupted_objects_and_overlapping_destination(tmp_path):
    from getinfo.discovery.workspace import clone_workspace

    source, _ = original_store(tmp_path / "source")
    with pytest.raises(ValueError, match="overlap"):
        clone_workspace(source.root, source.root / "nested")
    with source.connection() as conn:
        relative = conn.execute("SELECT object_path FROM source_document_versions_v2").fetchone()[0]
    (source.objects / relative).write_bytes(b"corrupted")
    with pytest.raises(ValueError, match="hash"):
        clone_workspace(source.root, tmp_path / "pilot")


def test_backup_rejects_object_path_escape(tmp_path):
    from getinfo.discovery.workspace import clone_workspace

    source, _ = original_store(tmp_path / "source")
    with sqlite3.connect(source.db) as conn:
        conn.execute("UPDATE source_document_versions_v2 SET object_path='../auth.json'")
    with pytest.raises(ValueError, match="path"):
        clone_workspace(source.root, tmp_path / "pilot")
