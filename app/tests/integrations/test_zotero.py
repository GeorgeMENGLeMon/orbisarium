from __future__ import annotations

import hashlib
import json
import sqlite3
import urllib.request
from collections.abc import Iterator
from pathlib import Path

import pytest

from getinfo.integrations import (
    ZoteroBibliographicQueueAdapter,
    ZoteroQueueManifest,
    ZoteroQueueReceipt,
    ZoteroSyncRecord,
    build_zotero_queue_manifest,
)
from getinfo.integrations.zotero import validate_zotero_queue_artifacts
from getinfo.storage.sqlite_capsule import init_sqlite


_NOW = "2026-08-24T08:00:00Z"


@pytest.fixture
def zotero_queue_connection(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    database = init_sqlite(tmp_path / "zotero-queue.sqlite")
    connection = sqlite3.connect(database)
    connection.execute(
        """
        INSERT INTO research_topics
          (id, title, status, priority, raw_json, created_at, updated_at)
        VALUES
          ('topic_agent_systems', 'Agent Systems', 'active', 'p1', '{}', ?, ?),
          ('topic_other', 'Other Topic', 'active', 'p2', '{}', ?, ?)
        """,
        (_NOW, _NOW, _NOW, _NOW),
    )
    connection.execute(
        """
        INSERT INTO research_dossiers
          (id, slug, title, thesis, status, maturity, priority, privacy_scope,
           primary_topic_id, version, created_at, updated_at, raw_json)
        VALUES
          ('dossier_agent_systems', 'agent-systems', 'Agent Systems', 'Test thesis',
           'investigating', 'developing', 'p1', 'private', 'topic_agent_systems',
           1, ?, ?, ?),
          ('dossier_agent_systems_alt', 'agent-systems-alt', 'Agent Systems Alt',
           'Alternative dossier', 'investigating', 'developing', 'p1', 'private',
           'topic_agent_systems', 1, ?, ?, '{}')
        """,
        (
            _NOW,
            _NOW,
            json.dumps(
                {
                    "studyos_note_path": (
                        "/Users/mengqingliu/StudyOS/_Inbox/GetInformation/"
                        "Dossiers/agent-systems.md"
                    ),
                    "raw_private_full_text": "DOSSIER PRIVATE TEXT SENTINEL",
                },
                sort_keys=True,
            ),
            _NOW,
            _NOW,
        ),
    )

    publications = (
        (
            "pub_url",
            "entity_url",
            "URL Linked Paper",
            "https://example.org/papers/url-linked",
            "https://example.org/papers/url-linked.pdf",
            "Systems",
            "2025-02-01T00:00:00Z",
            "10.5555/url-linked",
            "2502.00001v1",
            {
                "authors": ["URL Author"],
                "canonical_pdf_path": "/private/papers/url-linked.pdf",
                "raw_private_full_text": "PUBLICATION PRIVATE TEXT SENTINEL",
            },
        ),
        (
            "pub_event",
            "entity_event",
            "Event Linked Paper",
            "https://example.org/papers/event-linked",
            None,
            "Agents",
            "2024-11-15T00:00:00Z",
            None,
            "2411.00002v2",
            {"authors": ["Event Author"]},
        ),
        (
            "pub_private",
            "entity_private",
            "Private Evidence Paper",
            "https://example.org/papers/private-only",
            None,
            "Private Venue",
            "2024-09-01T00:00:00Z",
            None,
            None,
            {"authors": ["Private Author"]},
        ),
        (
            "pub_other_topic",
            "entity_other",
            "Other Topic Paper",
            "https://example.org/papers/other-topic",
            None,
            "Other Venue",
            "2024-08-01T00:00:00Z",
            None,
            None,
            {"authors": ["Other Author"]},
        ),
        (
            "pub_raw_json_only",
            "entity_raw_json_only",
            "Raw JSON Topic Mention",
            "https://example.org/papers/raw-json-only",
            None,
            "Noise Venue",
            "2024-07-01T00:00:00Z",
            None,
            None,
            {"authors": ["Noise Author"], "topic_ids": ["topic_agent_systems"]},
        ),
        (
            "pub_conflicting_event",
            "entity_conflicting_event",
            "Conflicting Event Paper",
            "https://example.org/papers/conflicting-event",
            None,
            "Noise Venue",
            "2024-06-01T00:00:00Z",
            None,
            None,
            {"authors": ["Conflict Author"]},
        ),
    )
    connection.executemany(
        """
        INSERT INTO publications
          (id, entity_id, title, canonical_url, pdf_url, venue, published_at,
           doi, arxiv_id, raw_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (*publication[:-1], json.dumps(publication[-1], sort_keys=True))
            for publication in publications
        ],
    )
    connection.executemany(
        """
        INSERT INTO topic_evidence
          (id, topic_id, evidence_type, ref_id, source_id, evidence_url, strength,
           layer, privacy_level, observed_at, raw_json)
        VALUES (?, ?, 'paper', ?, ?, ?, 90, 'fact', ?, ?, '{}')
        """,
        (
            (
                "te_url",
                "topic_agent_systems",
                "norm_url_conflict",
                "src_public_url",
                "https://example.org/papers/url-linked",
                "public",
                _NOW,
            ),
            (
                "te_event",
                "topic_agent_systems",
                "norm_event",
                "src_public_event",
                "https://example.org/events/event-linked",
                "public",
                _NOW,
            ),
            (
                "te_private",
                "topic_agent_systems",
                "norm_private",
                "src_private",
                "https://example.org/papers/private-only",
                "private_personalized",
                _NOW,
            ),
            (
                "te_other_topic",
                "topic_other",
                "norm_other",
                "src_other",
                "https://example.org/papers/other-topic",
                "public",
                _NOW,
            ),
        ),
    )
    connection.executemany(
        """
        INSERT INTO event_entities (event_id, entity_id, role, confidence, evidence)
        VALUES (?, ?, 'publication', 0.95, 'fixture')
        """,
        (
            ("norm_event", "pub_event"),
            ("norm_url_conflict", "pub_conflicting_event"),
            ("norm_private", "pub_private"),
        ),
    )
    connection.executemany(
        """
        INSERT INTO dossier_evidence
          (id, dossier_id, evidence_id, evidence_type, ref_type, ref_id,
           source_document_id, document_chunk_id, relation_type, claim_type,
           confidence, privacy_scope, position, added_at, raw_json)
        VALUES (?, ?, ?, 'paper', 'topic_evidence', ?, NULL, NULL,
                'supports', 'fact', 0.95, 'public', 0, ?, '{}')
        """,
        (
            (
                "de_agent_systems_url",
                "dossier_agent_systems",
                "te_url",
                "te_url",
                _NOW,
            ),
            (
                "de_agent_systems_alt_event",
                "dossier_agent_systems_alt",
                "te_event",
                "te_event",
                _NOW,
            ),
        ),
    )
    connection.commit()
    try:
        yield connection
    finally:
        connection.close()


def _publication(
    publication_id: str = "pub_agent_memory",
    *,
    title: str = "  Durable   Memory for Agent Systems  ",
) -> dict[str, object]:
    return {
        "id": publication_id,
        "title": title,
        "authors": ["Ada Lovelace", "Alan Turing", "Ada Lovelace"],
        "published_at": "2024-03-12T08:30:00Z",
        "doi": "https://doi.org/10.1000/Agent.Memory",
        "arxiv_id": "https://arxiv.org/abs/2401.01234v2",
        "canonical_url": "https://arxiv.org/abs/2401.01234v2",
        "canonical_pdf_path": (
            "/Users/mengqingliu/StudyOS/Research/AI/Papers/Library/agent-memory.pdf"
        ),
        "evidence_ids": ["ev-b", "ev-a", "ev-b"],
        "provenance_ids": ["prov-source", "prov-capture", "prov-source"],
    }


def _build_ready_manifest(
    publications: list[dict[str, object]],
) -> ZoteroQueueManifest:
    return build_zotero_queue_manifest(
        publications,
        topic={"id": "topic-agent-systems"},
        dossier={
            "id": "dossier-agent-systems",
            "privacy_scope": "private",
            "studyos_note_path": (
                "/Users/mengqingliu/StudyOS/_Inbox/GetInformation/"
                "Dossiers/agent-systems.md"
            ),
        },
        credentials_available=True,
        api_available=True,
    )


def test_builds_complete_zotero_sync_record_from_topic_and_dossier_metadata() -> None:
    manifest = _build_ready_manifest([_publication()])

    assert manifest.status == "ready_for_sync"
    assert manifest.queue_kind == "studyos_zotero_queue"
    assert manifest.schema_version == 2
    assert manifest.handoff is None
    assert len(manifest.manifest_sha256) == 64
    assert manifest.queue_id.startswith("zotero_queue_")

    record = manifest.records[0]
    assert isinstance(record, ZoteroSyncRecord)
    assert record.publication_id == "pub_agent_memory"
    assert record.doi == "10.1000/agent.memory"
    assert record.arxiv_id == "2401.01234v2"
    assert record.title == "Durable Memory for Agent Systems"
    assert record.authors == ("Ada Lovelace", "Alan Turing")
    assert record.year == 2024
    assert record.citekey == "getinfo_pub_agent_memory"
    assert record.canonical_pdf_path == (
        "/Users/mengqingliu/StudyOS/Research/AI/Papers/Library/agent-memory.pdf"
    )
    assert record.dossier_id == "dossier-agent-systems"
    assert record.topic_ids == ("topic-agent-systems",)
    assert record.reading_state == "unread"
    assert record.studyos_note_path.endswith("Dossiers/agent-systems.md")
    assert record.evidence_ids == ("ev-a", "ev-b")
    assert record.provenance_ids == ("prov-capture", "prov-source")
    assert record.privacy_scope == "private"
    assert record.full_text_included is False
    assert record.content_policy == "bibliographic_metadata_only"
    assert len(record.record_sha256) == 64


def test_queue_manifest_is_deterministic_for_equivalent_unordered_metadata() -> None:
    first_publication = _publication()
    second_publication = _publication(
        "pub_tool_agents",
        title="Tool Use in Language Model Agents",
    )
    second_publication.update(
        {
            "doi": "10.5555/tool-agents",
            "arxiv_id": None,
            "canonical_pdf_path": None,
            "evidence_ids": ["ev-d", "ev-c"],
            "provenance_ids": ["prov-d", "prov-c"],
        }
    )

    first = _build_ready_manifest([second_publication, first_publication])
    first_publication["evidence_ids"] = ["ev-b", "ev-a"]
    first_publication["provenance_ids"] = ["prov-source", "prov-capture"]
    second = _build_ready_manifest([first_publication, second_publication])

    assert first.model_dump(mode="json") == second.model_dump(mode="json")
    assert [item.publication_id for item in first.records] == [
        "pub_agent_memory",
        "pub_tool_agents",
    ]


def test_missing_zotero_capabilities_create_non_blocking_handoff() -> None:
    manifest = build_zotero_queue_manifest(
        [_publication()],
        dossier={"id": "dossier-agent-systems"},
        credentials_available=False,
        api_available=False,
    )

    assert manifest.status == "queued_handoff"
    assert manifest.research_blocking is False
    assert manifest.import_policy.mode == "handoff_only"
    assert manifest.import_policy.mutates_zotero_database is False
    assert manifest.import_policy.copies_full_text is False
    assert manifest.handoff is not None
    assert manifest.handoff.status == "queued_non_blocking"
    assert manifest.handoff.blocks_research is False
    assert manifest.handoff.reason_codes == (
        "zotero_credentials_missing",
        "zotero_api_unavailable",
    )


def test_adapter_does_not_infer_credentials_or_call_the_network(
    monkeypatch,
) -> None:
    monkeypatch.setenv("ZOTERO_API_KEY", "must-not-be-read")

    def fail_network(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("Zotero metadata adapter attempted a network call")

    monkeypatch.setattr(urllib.request, "urlopen", fail_network)
    adapter = ZoteroBibliographicQueueAdapter()

    manifest = adapter.build(
        [_publication()],
        dossier={"id": "dossier-agent-systems"},
    )

    payload = json.dumps(manifest.model_dump(mode="json"), sort_keys=True)
    assert manifest.status == "queued_handoff"
    assert manifest.handoff is not None
    assert "zotero_credentials_missing" in manifest.handoff.reason_codes
    assert "must-not-be-read" not in payload


def test_private_full_text_and_non_pdf_artifacts_never_enter_queue_records() -> None:
    publication = _publication()
    publication.update(
        {
            "canonical_pdf_path": "/private/evidence/paper.fulltext.txt",
            "privacy_scope": "private_personalized",
            "raw_private_full_text": "PRIVATE FULL TEXT SENTINEL",
            "full_text": "COPYRIGHTED FULL TEXT SENTINEL",
            "body": "PRIVATE BODY SENTINEL",
        }
    )

    manifest = _build_ready_manifest([publication])
    record = manifest.records[0]
    dumped = manifest.model_dump(mode="json")
    payload = json.dumps(dumped, sort_keys=True)
    queued_record = dumped["records"][0]

    assert record.canonical_pdf_path is None
    assert record.privacy_scope == "private_personalized"
    assert record.full_text_included is False
    assert record.boundary_reasons == (
        "non_pdf_canonical_path_omitted",
        "private_full_text_omitted",
    )
    assert "PRIVATE FULL TEXT SENTINEL" not in payload
    assert "COPYRIGHTED FULL TEXT SENTINEL" not in payload
    assert "PRIVATE BODY SENTINEL" not in payload
    assert "raw_private_full_text" not in queued_record
    assert "full_text" not in queued_record
    assert "body" not in queued_record


def test_remote_pdf_url_is_metadata_not_a_canonical_local_pdf_path() -> None:
    publication = _publication()
    publication["canonical_pdf_path"] = "https://arxiv.org/pdf/2401.01234.pdf"

    record = _build_ready_manifest([publication]).records[0]

    assert record.canonical_pdf_path is None
    assert record.boundary_reasons == ("remote_pdf_path_omitted",)


def test_copyright_restricted_pdf_is_kept_out_of_the_queue() -> None:
    publication = _publication()
    publication["pdf_storage_authorized"] = False

    record = _build_ready_manifest([publication]).records[0]

    assert record.canonical_pdf_path is None
    assert record.boundary_reasons == (
        "copyright_restricted_pdf_path_omitted",
    )


def test_sqlite_queue_selects_only_exact_public_topic_publications(
    zotero_queue_connection: sqlite3.Connection,
) -> None:
    adapter = ZoteroBibliographicQueueAdapter()
    changes_before = zotero_queue_connection.total_changes

    manifest = adapter.build_from_sqlite(
        zotero_queue_connection,
        topic_id="topic_agent_systems",
        dossier_id="dossier_agent_systems",
        run_id="run_zotero_fixture",
    )

    assert zotero_queue_connection.total_changes == changes_before
    assert manifest.status == "queued_handoff"
    assert manifest.research_blocking is False
    assert manifest.topic_id == "topic_agent_systems"
    assert manifest.dossier_id == "dossier_agent_systems"
    assert [record.publication_id for record in manifest.records] == ["pub_url"]

    records = {record.publication_id: record for record in manifest.records}
    assert records["pub_url"].evidence_ids == ("te_url",)
    assert records["pub_url"].provenance_ids == (
        "norm_url_conflict",
        "src_public_url",
    )
    assert records["pub_url"].privacy_scope == "public"

    payload = json.dumps(manifest.model_dump(mode="json"), sort_keys=True)
    assert "Private Evidence Paper" not in payload
    assert "Other Topic Paper" not in payload
    assert "Raw JSON Topic Mention" not in payload
    assert "Conflicting Event Paper" not in payload
    assert "DOSSIER PRIVATE TEXT SENTINEL" not in payload
    assert "PUBLICATION PRIVATE TEXT SENTINEL" not in payload


def test_same_topic_dossiers_queue_only_their_frozen_dossier_evidence(
    zotero_queue_connection: sqlite3.Connection,
) -> None:
    adapter = ZoteroBibliographicQueueAdapter()

    primary = adapter.build_from_sqlite(
        zotero_queue_connection,
        topic_id="topic_agent_systems",
        dossier_id="dossier_agent_systems",
        run_id="run_primary_dossier",
    )
    alternate = adapter.build_from_sqlite(
        zotero_queue_connection,
        topic_id="topic_agent_systems",
        dossier_id="dossier_agent_systems_alt",
        run_id="run_alternate_dossier",
    )

    assert [record.publication_id for record in primary.records] == ["pub_url"]
    assert [record.publication_id for record in alternate.records] == ["pub_event"]
    assert primary.records[0].dossier_id == "dossier_agent_systems"
    assert alternate.records[0].dossier_id == "dossier_agent_systems_alt"
    assert primary.records[0].evidence_ids == ("te_url",)
    assert alternate.records[0].evidence_ids == ("te_event",)


def test_sqlite_queue_accepts_exact_publication_chunk_bound_to_the_dossier(
    zotero_queue_connection: sqlite3.Connection,
) -> None:
    zotero_queue_connection.execute(
        """
        INSERT INTO dossier_evidence
          (id, dossier_id, evidence_id, evidence_type, ref_type, ref_id,
           source_document_id, document_chunk_id, relation_type, claim_type,
           confidence, privacy_scope, position, added_at, raw_json)
        VALUES ('de_direct_publication_chunk', 'dossier_agent_systems',
                'publication:pub_event:chunk:chunk_event', 'paper_chunk',
                'publication', 'pub_event', 'doc_event', 'chunk_event',
                'supports', 'fact', 0.97, 'public', 2, ?, '{}')
        """,
        (_NOW,),
    )
    zotero_queue_connection.commit()

    manifest = ZoteroBibliographicQueueAdapter().build_from_sqlite(
        zotero_queue_connection,
        topic_id="topic_agent_systems",
        dossier_id="dossier_agent_systems",
        run_id="run_direct_publication_chunk",
    )

    records = {record.publication_id: record for record in manifest.records}
    assert sorted(records) == ["pub_event", "pub_url"]
    assert records["pub_event"].evidence_ids == (
        "de_direct_publication_chunk",
        "publication:pub_event:chunk:chunk_event",
    )
    assert records["pub_event"].provenance_ids == (
        "chunk_event",
        "doc_event",
        "pub_event",
    )


def test_persisted_sqlite_queue_is_hash_verified_path_safe_and_replayable(
    tmp_path: Path,
    zotero_queue_connection: sqlite3.Connection,
) -> None:
    artifact_root = tmp_path / "queue-artifacts"
    adapter = ZoteroBibliographicQueueAdapter()
    changes_before = zotero_queue_connection.total_changes

    first = adapter.persist(
        zotero_queue_connection,
        topic_id="topic_agent_systems",
        dossier_id="dossier_agent_systems",
        run_id="../../run_zotero_fixture",
        artifact_dir=artifact_root,
    )

    manifest_path = Path(first.artifact_path)
    receipt_path = Path(first.receipt_path)
    resolved_root = artifact_root.resolve()
    assert manifest_path.is_relative_to(resolved_root)
    assert receipt_path.is_relative_to(resolved_root)
    assert manifest_path.name == "manifest.json"
    assert receipt_path.name == "receipt.json"
    assert ".." not in manifest_path.relative_to(resolved_root).parts

    manifest_bytes = manifest_path.read_bytes()
    receipt_bytes = receipt_path.read_bytes()
    manifest = ZoteroQueueManifest.model_validate_json(manifest_bytes)
    receipt = ZoteroQueueReceipt.model_validate_json(receipt_bytes)

    assert receipt == first
    assert receipt.run_id == "../../run_zotero_fixture"
    assert receipt.topic_id == "topic_agent_systems"
    assert receipt.dossier_id == "dossier_agent_systems"
    assert receipt.record_count == 1
    assert receipt.status == "queued_handoff"
    assert receipt.research_blocking is False
    assert receipt.manifest_sha256 == hashlib.sha256(manifest_bytes).hexdigest()
    assert receipt.queue_manifest_sha256 == manifest.manifest_sha256
    assert receipt.queue_id == manifest.queue_id
    assert not list(resolved_root.rglob("*.tmp"))
    assert not list(resolved_root.rglob("*.pdf"))
    assert zotero_queue_connection.total_changes == changes_before

    manifest_mtime = manifest_path.stat().st_mtime_ns
    receipt_mtime = receipt_path.stat().st_mtime_ns
    second = adapter.persist(
        zotero_queue_connection,
        topic_id="topic_agent_systems",
        dossier_id="dossier_agent_systems",
        run_id="../../run_zotero_fixture",
        artifact_dir=artifact_root,
    )

    assert second == first
    assert manifest_path.read_bytes() == manifest_bytes
    assert receipt_path.read_bytes() == receipt_bytes
    assert manifest_path.stat().st_mtime_ns == manifest_mtime
    assert receipt_path.stat().st_mtime_ns == receipt_mtime
    assert zotero_queue_connection.total_changes == changes_before


def test_validation_invalidates_queue_when_dossier_note_path_changes(
    tmp_path: Path,
    zotero_queue_connection: sqlite3.Connection,
) -> None:
    artifact_root = tmp_path / "queue-artifacts"
    receipt = ZoteroBibliographicQueueAdapter().persist(
        zotero_queue_connection,
        topic_id="topic_agent_systems",
        dossier_id="dossier_agent_systems",
        run_id="run_zotero_note_path_mutation",
        artifact_dir=artifact_root,
    )
    receipt_payload = receipt.model_dump(mode="json")

    assert (
        validate_zotero_queue_artifacts(
            receipt_payload,
            artifact_dir=artifact_root,
            connection=zotero_queue_connection,
        )
        is None
    )

    dossier_raw_json = json.loads(
        zotero_queue_connection.execute(
            "SELECT raw_json FROM research_dossiers WHERE id=?",
            ("dossier_agent_systems",),
        ).fetchone()[0]
    )
    dossier_raw_json["studyos_note_path"] = (
        "/Users/mengqingliu/StudyOS/_Inbox/GetInformation/"
        "Dossiers/agent-systems-renamed.md"
    )
    zotero_queue_connection.execute(
        "UPDATE research_dossiers SET raw_json=? WHERE id=?",
        (
            json.dumps(dossier_raw_json, sort_keys=True),
            "dossier_agent_systems",
        ),
    )
    zotero_queue_connection.commit()

    assert validate_zotero_queue_artifacts(
        receipt_payload,
        artifact_dir=artifact_root,
        connection=zotero_queue_connection,
    ) == "zotero_database_snapshot_mismatch"
