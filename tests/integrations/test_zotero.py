from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

from getinfo.integrations.zotero import export_dossier_papers_to_zotero
from getinfo.storage.sqlite_capsule import init_sqlite


def test_zotero_queue_exports_traceable_bibtex_ris_and_manifest(
    tmp_path: Path,
) -> None:
    db_path = init_sqlite(tmp_path / "run.sqlite")
    artifact_dir = tmp_path / "artifacts"
    artifact_dir.mkdir()
    import_root = tmp_path / "Zotero_Import"
    pdf_path = tmp_path / "papers" / "world-models.pdf"
    pdf_path.parent.mkdir()
    pdf_path.write_bytes(b"%PDF-1.4\nfixture\n")
    snapshot = {
        "dossier": {
            "id": "dossier_world_model",
            "slug": "world-model-program",
            "title": "World Model Research Program",
            "primary_topic_id": "topic_world_model",
            "privacy_scope": "private",
            "raw": {"sync_run_id": "zotero_run"},
        },
        "evidence": [
            {
                "evidence_id": "evidence_world_model",
                "ref_type": "publication",
                "ref_id": "paper_world_model",
                "privacy_scope": "public",
            }
        ],
        "questions": [],
        "claims": [],
        "hypotheses": [],
        "forecasts": [],
        "actions": [],
        "events": [],
    }
    canonical = json.dumps(
        snapshot,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    snapshot_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO research_dossiers
              (id, slug, title, thesis, status, maturity, priority, privacy_scope,
               primary_topic_id, version, created_at, updated_at, raw_json)
            VALUES
              ('dossier_world_model', 'world-model-program',
               'World Model Research Program', 'Intervention-aware evaluation.',
               'experimenting', 'grounded', 'p0', 'private',
               'topic_world_model', 1,
               '2026-07-26T00:00:00Z', '2026-07-26T00:00:00Z', '{}')
            """
        )
        conn.execute(
            """
            INSERT INTO dossier_snapshots
              (id, dossier_id, dossier_version, event_sequence_no, snapshot_json,
               content_sha256, created_at)
            VALUES
              ('snapshot_world_model', 'dossier_world_model', 1, 0, ?, ?,
               '2026-07-26T00:00:00Z')
            """,
            (canonical, snapshot_hash),
        )
        conn.execute(
            """
            INSERT INTO publications
              (id, entity_id, title, canonical_url, pdf_url, venue, published_at,
               doi, arxiv_id, raw_json)
            VALUES
              ('paper_world_model', NULL, 'Intervention-Aware World Models',
               'https://arxiv.org/abs/2607.00001',
               'https://arxiv.org/pdf/2607.00001', 'arXiv',
               '2026-07-01', '10.48550/arXiv.2607.00001', '2607.00001', ?)
            """,
            (
                json.dumps(
                    {
                        "authors": ["Ada Researcher", "Lin Scientist"],
                        "abstract": "A benchmark for intervention-aware prediction.",
                        "keywords": ["world models", "evaluation"],
                        "citekey": "researcherInterventionAwareWorld2026",
                        "canonical_pdf_path": str(pdf_path),
                    }
                ),
            ),
        )
        conn.execute(
            """
            INSERT INTO paper_atlases
              (id, dossier_id, focal_paper_id, privacy_scope, created_at)
            VALUES
              ('atlas_world_model', 'dossier_world_model', 'paper_world_model',
               'private', '2026-07-26T00:00:00Z')
            """
        )
        conn.execute(
            """
            INSERT INTO publications
              (id, entity_id, title, canonical_url, pdf_url, venue, published_at,
               doi, arxiv_id, raw_json)
            VALUES
              ('paper_related', NULL, 'Causal Representation Baselines',
               'https://example.org/causal-representation-baselines',
               NULL, 'ICLR', '2025-05-01', NULL, NULL, ?)
            """,
            (
                json.dumps(
                    {
                        "authors": ["Mina Evaluator"],
                        "citekey": "evaluatorCausalRepresentation2025",
                    }
                ),
            ),
        )
        atlas_payload = {
            "nodes": [
                {
                    "id": "paper_world_model",
                    "entity_id": "paper_world_model",
                    "node_type": "paper",
                    "evidence_ids": ["evidence_world_model"],
                },
                {
                    "id": "paper_related",
                    "entity_id": "paper_related",
                    "node_type": "paper",
                    "evidence_ids": ["evidence_related"],
                },
            ]
        }
        conn.execute(
            """
            INSERT INTO paper_atlas_versions
              (id, atlas_id, version, schema_version, payload_json, payload_sha256,
               created_at)
            VALUES
              ('atlas_world_model_v1', 'atlas_world_model', 1, 1, ?, ?,
               '2026-07-26T00:00:00Z')
            """,
            (
                json.dumps(atlas_payload, sort_keys=True),
                hashlib.sha256(
                    json.dumps(atlas_payload, sort_keys=True).encode("utf-8")
                ).hexdigest(),
            ),
        )
        conn.execute(
            """
            INSERT INTO artifacts
              (id, run_id, artifact_type, uri, created_at, raw_json)
            VALUES
              ('dossier_note_artifact', 'earlier_run', 'dossier_research_markdown',
               '/notes/world-model-program.md', '2026-07-26T00:00:00Z', '{}')
            """
        )
        conn.execute(
            """
            INSERT INTO report_outputs
              (id, run_id, product_id, title, status, markdown_artifact_id,
               source_event_ids_json, target_channels_json, created_at, updated_at,
               raw_json)
            VALUES
              ('dossier_note_output', 'earlier_run', 'dossier_research_note',
               'World Model Research Program', 'rendered',
               'dossier_note_artifact', '[]', '["studyos_export"]',
               '2026-07-26T00:00:00Z', '2026-07-26T00:00:00Z',
               '{"dossier_id":"dossier_world_model"}')
            """
        )
        conn.execute(
            """
            INSERT INTO studyos_exports
              (id, run_id, report_output_id, product_id, export_kind, status,
               source_path, target_path, privacy_scope, evidence_ids_json,
               created_at, updated_at, raw_json)
            VALUES
              ('studyos_dossier_world_model', 'earlier_run',
               'dossier_note_output', 'dossier_research_note', 'studyos_vault',
               'exported', '/notes/world-model-program.md',
               '/StudyOS/_Inbox/GetInformation/Dossiers/world-model-program.md',
               'private', '["evidence_world_model"]',
               '2026-07-26T00:00:00Z', '2026-07-26T00:00:00Z', '{}')
            """
        )
        conn.commit()

        result = export_dossier_papers_to_zotero(
            conn,
            run_id="zotero_run",
            artifact_dir=artifact_dir,
            import_root=import_root,
        )
        repeated = export_dossier_papers_to_zotero(
            conn,
            run_id="zotero_run",
            artifact_dir=artifact_dir,
            import_root=import_root,
        )

        assert result["status"] == "pass"
        assert result["publication_count"] == 1
        assert result["requested_dossier_count"] == 1
        assert result["representation_receipt_count"] == 1
        assert result["current_run_bound_dossier_count"] == 1
        assert result["direct_identifier_representation_count"] == 1
        assert result["represented_dossier_count"] == 1
        assert result["unrepresented_dossier_ids"] == []
        assert result["output_file_count"] == 3
        assert len(result["output_files"]) == 3
        assert result["dossier_representation_receipts"] == [
            {
                "dossier_id": "dossier_world_model",
                "snapshot_id": "snapshot_world_model",
                "snapshot_sha256": snapshot_hash,
                "source_run_id": "zotero_run",
                "status": "represented",
                "direct_publication_ids": ["paper_world_model"],
                "represented_publication_ids": ["paper_world_model"],
                "representations": [
                    {
                        "publication_id": "paper_world_model",
                        "evidence_ids": ["evidence_world_model"],
                        "identifier_types": [
                            "arxiv_id",
                            "canonical_url",
                            "doi",
                        ],
                    }
                ],
                "blockers": [],
            }
        ]
        assert repeated["batch_id"] == result["batch_id"]
        bibtex = Path(result["bibtex_path"]).read_text(encoding="utf-8")
        ris = Path(result["ris_path"]).read_text(encoding="utf-8")
        manifest = json.loads(
            Path(result["manifest_path"]).read_text(encoding="utf-8")
        )
        assert "@misc{researcherInterventionAwareWorld2026," in bibtex
        assert "doi = {10.48550/arXiv.2607.00001}" in bibtex
        assert f"file = {{{pdf_path}}}" in bibtex
        assert "N1  - GetInformation dossier: dossier_world_model" in ris
        records = {
            record["publication_id"]: record for record in manifest["records"]
        }
        assert records["paper_world_model"]["dossier_ids"] == [
            "dossier_world_model"
        ]
        assert records["paper_world_model"]["evidence_ids"] == [
            "evidence_world_model"
        ]
        assert (
            records["paper_world_model"]["studyos_note_path"]
            == "/StudyOS/_Inbox/GetInformation/Dossiers/world-model-program.md"
        )
        assert "paper_related" not in records
        assert (
            conn.execute(
                """
                SELECT COUNT(*)
                FROM artifacts
                WHERE artifact_type LIKE 'zotero_import_%'
                """
            ).fetchone()[0]
            == 3
        )


def _snapshot_payload(
    *,
    dossier_id: str,
    topic_id: str,
    source_run_id: str,
    publication_id: str | None,
) -> tuple[str, str]:
    evidence = []
    if publication_id:
        evidence.append(
            {
                "evidence_id": f"evidence_{dossier_id}",
                "ref_type": "publication",
                "ref_id": publication_id,
                "privacy_scope": "public",
            }
        )
    snapshot = {
        "dossier": {
            "id": dossier_id,
            "primary_topic_id": topic_id,
            "raw": {"sync_run_id": source_run_id},
        },
        "evidence": evidence,
        "questions": [],
        "claims": [],
        "hypotheses": [],
        "forecasts": [],
        "actions": [],
        "events": [],
    }
    canonical = json.dumps(
        snapshot,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return canonical, hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _insert_dossier_snapshot(
    conn: sqlite3.Connection,
    *,
    dossier_id: str,
    topic_id: str,
    source_run_id: str,
    publication_id: str | None,
) -> None:
    snapshot_json, snapshot_sha256 = _snapshot_payload(
        dossier_id=dossier_id,
        topic_id=topic_id,
        source_run_id=source_run_id,
        publication_id=publication_id,
    )
    conn.execute(
        """
        INSERT INTO research_dossiers
          (id, slug, title, thesis, status, maturity, priority, privacy_scope,
           primary_topic_id, version, created_at, updated_at, raw_json)
        VALUES (?, ?, ?, 'thesis', 'researching', 'grounded', 'p0', 'private',
                ?, 1, '2026-08-01T00:00:00Z', '2026-08-01T00:00:00Z', '{}')
        """,
        (dossier_id, dossier_id, dossier_id, topic_id),
    )
    conn.execute(
        """
        INSERT INTO dossier_snapshots
          (id, dossier_id, dossier_version, event_sequence_no, snapshot_json,
           content_sha256, created_at)
        VALUES (?, ?, 1, 0, ?, ?, '2026-08-01T00:00:00Z')
        """,
        (
            f"snapshot_{dossier_id}",
            dossier_id,
            snapshot_json,
            snapshot_sha256,
        ),
    )


def _insert_publication(
    conn: sqlite3.Connection,
    *,
    publication_id: str,
    canonical_url: str | None = None,
    doi: str | None = None,
    arxiv_id: str | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO publications
          (id, entity_id, title, canonical_url, pdf_url, venue, published_at,
           doi, arxiv_id, raw_json)
        VALUES (?, NULL, ?, ?, NULL, 'fixture', '2026-08-01', ?, ?, '{}')
        """,
        (
            publication_id,
            publication_id,
            canonical_url,
            doi,
            arxiv_id,
        ),
    )


def test_zotero_representation_rejects_topic_history_and_old_run_snapshots(
    tmp_path: Path,
) -> None:
    db_path = init_sqlite(tmp_path / "run.sqlite")
    artifact_dir = tmp_path / "artifacts"
    artifact_dir.mkdir()

    with sqlite3.connect(db_path) as conn:
        _insert_publication(
            conn,
            publication_id="paper_direct_current",
            canonical_url="https://arxiv.org/abs/2608.00001",
            arxiv_id="2608.00001",
        )
        _insert_publication(
            conn,
            publication_id="paper_topic_history",
            canonical_url="https://example.org/history",
        )
        _insert_publication(
            conn,
            publication_id="paper_direct_old",
            doi="10.1000/old-run",
        )
        _insert_dossier_snapshot(
            conn,
            dossier_id="dossier_current",
            topic_id="topic_shared",
            source_run_id="current_run",
            publication_id="paper_direct_current",
        )
        _insert_dossier_snapshot(
            conn,
            dossier_id="dossier_old",
            topic_id="topic_shared",
            source_run_id="old_run",
            publication_id="paper_direct_old",
        )
        conn.execute(
            """
            INSERT INTO topic_evidence
              (id, topic_id, evidence_type, ref_id, source_id, evidence_url,
               strength, layer, privacy_level, observed_at, raw_json)
            VALUES
              ('topic_history', 'topic_shared', 'paper',
               'paper_topic_history', 'historical_source',
               'https://example.org/history', 90, 'fact', 'public',
               '2026-07-01T00:00:00Z', '{}')
            """
        )
        conn.commit()

        result = export_dossier_papers_to_zotero(
            conn,
            run_id="current_run",
            artifact_dir=artifact_dir,
            dossier_ids=("dossier_current", "dossier_old"),
            import_root=tmp_path / "Zotero_Import",
        )

    assert result["status"] == "partial_quality_failure"
    assert result["publication_count"] == 1
    assert result["requested_dossier_count"] == 2
    assert result["representation_receipt_count"] == 2
    assert result["current_run_bound_dossier_count"] == 1
    assert result["direct_identifier_representation_count"] == 1
    assert result["represented_dossier_count"] == 1
    assert result["unrepresented_dossier_ids"] == ["dossier_old"]
    receipts = {
        receipt["dossier_id"]: receipt
        for receipt in result["dossier_representation_receipts"]
    }
    assert receipts["dossier_current"]["represented_publication_ids"] == [
        "paper_direct_current"
    ]
    assert receipts["dossier_old"]["represented_publication_ids"] == []
    assert receipts["dossier_old"]["blockers"] == [
        "snapshot_not_bound_to_current_run"
    ]
    assert all(
        "paper_topic_history" not in receipt["represented_publication_ids"]
        for receipt in receipts.values()
    )
    manifest = json.loads(Path(result["manifest_path"]).read_text(encoding="utf-8"))
    manifest_snapshots = {
        item["dossier_id"]: item for item in manifest["dossier_snapshots"]
    }
    assert manifest_snapshots["dossier_current"]["source_run_ids"] == [
        "current_run"
    ]
    assert manifest_snapshots["dossier_current"]["current_run_bound"] is True
    assert manifest_snapshots["dossier_old"]["source_run_ids"] == ["old_run"]
    assert manifest_snapshots["dossier_old"]["current_run_bound"] is False


def test_zotero_representation_requires_a_canonical_identifier(
    tmp_path: Path,
) -> None:
    db_path = init_sqlite(tmp_path / "run.sqlite")
    artifact_dir = tmp_path / "artifacts"
    artifact_dir.mkdir()

    with sqlite3.connect(db_path) as conn:
        _insert_publication(
            conn,
            publication_id="paper_without_identifier",
            canonical_url="relative/paper",
        )
        _insert_dossier_snapshot(
            conn,
            dossier_id="dossier_without_identifier",
            topic_id="topic_identifier",
            source_run_id="current_run",
            publication_id="paper_without_identifier",
        )
        conn.commit()

        result = export_dossier_papers_to_zotero(
            conn,
            run_id="current_run",
            artifact_dir=artifact_dir,
            dossier_ids=("dossier_without_identifier",),
            import_root=tmp_path / "Zotero_Import",
        )

    assert result["status"] == "partial_quality_failure"
    assert result["publication_count"] == 0
    assert result["requested_dossier_count"] == 1
    assert result["representation_receipt_count"] == 1
    assert result["current_run_bound_dossier_count"] == 1
    assert result["direct_identifier_representation_count"] == 0
    assert result["represented_dossier_count"] == 0
    assert result["unrepresented_dossier_ids"] == [
        "dossier_without_identifier"
    ]
    receipt = result["dossier_representation_receipts"][0]
    assert receipt["direct_publication_ids"] == [
        "paper_without_identifier"
    ]
    assert receipt["represented_publication_ids"] == []
    assert receipt["blockers"] == ["direct_publication_identifier_missing"]
