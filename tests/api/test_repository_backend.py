from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from getinfo.api.app import create_app
from getinfo.dossiers.models import DossierStatus, ResearchDossier
from getinfo.dossiers.sqlite_repository import SQLiteDossierRepository
from getinfo.paper_atlas.models import PaperAtlasArtifact, PaperNode
from getinfo.runtime.context import RuntimeContext
from getinfo.source_documents.repository import SourceDocumentRepository
from getinfo.source_documents.versioning import CapturedPage
from getinfo.sources.models import ProfileChannel
from getinfo.sources.profiles import ProfileService
from getinfo.storage.sqlite_capsule import init_sqlite


def _seed_runtime(tmp_path: Path) -> tuple[RuntimeContext, str, str, str]:
    context = RuntimeContext.for_test(tmp_path / "runtime", repo_root=tmp_path / "repo")
    init_sqlite(context.runtime_state_db)
    object_root = context.data_root / "source-objects"
    with sqlite3.connect(context.runtime_state_db) as connection:
        documents = SourceDocumentRepository(
            connection,
            object_root=object_root,
            dialect="sqlite",
        )
        version = documents.store_capture(
            CapturedPage.from_text(
                source_url="https://example.org/frontier-paper",
                title="Frontier Paper",
                text="<h1>Frontier Paper</h1><p>Complete evidence.</p>",
                content_type="text/html",
                privacy_scope="public",
                rights_basis="public_reference",
                capture_method="official_html",
                author="Researcher",
                publisher="Example Lab",
                captured_at="2026-07-26T00:00:00Z",
            )
        )
        documents.store_clean_representation(
            document_id=version.document_id,
            original_version_id=version.id,
            cleaner_version="test-cleaner-v1",
            markdown="# Frontier Paper\n\nComplete evidence.",
        )
        connection.execute(
            """
            INSERT INTO normalized_events
              (id, raw_event_id, canonical_url, fingerprint, normalized_json)
            VALUES ('event-api-integration', NULL, ?, 'fingerprint-api-integration', ?)
            """,
            (
                "https://example.org/frontier-paper",
                json.dumps(
                    {
                        "title": "Frontier Paper",
                        "source_id": "source-api-integration",
                    }
                ),
            ),
        )
        connection.execute(
            """
            UPDATE source_documents
            SET normalized_event_id='event-api-integration'
            WHERE id=?
            """,
            (version.document_id,),
        )

        dossier = ResearchDossier(
            id="dossier-api-integration",
            slug="api-integration",
            title="API Integration",
            thesis="Repository-backed API reads real state.",
            status=DossierStatus.INVESTIGATING,
            maturity="grounded",
            priority="p0",
            privacy_scope="private",
            primary_topic_id="topic-api",
            version=1,
            created_at="2026-07-26T00:00:00Z",
            updated_at="2026-07-26T00:00:00Z",
        )
        dossier_repository = SQLiteDossierRepository(connection)
        dossier_repository.create(dossier)
        connection.execute(
            """
            INSERT INTO dossier_evidence
              (id, dossier_id, evidence_id, evidence_type, ref_type, ref_id,
               source_document_id, document_chunk_id, relation_type, claim_type,
               confidence, privacy_scope, position, added_at, raw_json)
            VALUES
              ('dossier-evidence-api-integration', ?, 'evidence-api-integration',
               'document', 'normalized_event', 'event-api-integration', ?, NULL,
               'supports', 'fact', 0.95, 'public', 0,
               '2026-07-26T00:00:00Z', ?)
            """,
            (
                dossier.id,
                version.document_id,
                json.dumps(
                    {
                        "normalized_event_id": "event-api-integration",
                        "source_id": "source-api-integration",
                    }
                ),
            ),
        )
        connection.executemany(
            """
            INSERT INTO entities
              (id, entity_type, display_name, canonical_url, status, priority,
               trust_score, raw_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, 'active', 'p0', 90, '{}',
                    '2026-07-26T00:00:00Z', '2026-07-26T00:00:00Z')
            """,
            (
                (
                    "entity-api-researcher",
                    "person",
                    "API Researcher",
                    "https://example.org/researcher",
                ),
                (
                    "entity-api-lab",
                    "organization",
                    "Example Lab",
                    "https://example.org/lab",
                ),
            ),
        )
        connection.execute(
            """
            INSERT INTO event_entities (event_id, entity_id, role, confidence, evidence)
            VALUES ('event-api-integration', 'entity-api-researcher', 'author', 0.98,
                    'evidence-api-integration')
            """
        )
        connection.execute(
            """
            INSERT INTO entity_edges
              (id, from_entity_id, to_entity_id, edge_type, confidence, evidence_url,
               evidence_event_id, raw_json, first_seen_at, last_seen_at)
            VALUES
              ('edge-api-affiliation', 'entity-api-researcher', 'entity-api-lab',
               'works_at', 0.93, 'https://example.org/frontier-paper',
               'event-api-integration', '{}',
               '2026-07-26T00:00:00Z', '2026-07-26T00:00:00Z')
            """
        )

        atlas = PaperAtlasArtifact(
            id="atlas-api-integration",
            schema_version=2,
            dossier_id=dossier.id,
            focal_paper_id="paper-api-integration",
            privacy_scope="private",
            nodes=(
                PaperNode(
                    id="paper-api-integration",
                    label="Frontier Paper",
                    node_type="paper",
                    claim_type="fact",
                    confidence=0.95,
                    evidence_ids=("evidence-api-integration",),
                    discovery_method="official_metadata",
                    document_id=version.document_id,
                ),
            ),
            edges=(),
            clusters=(),
            taxonomy={"field": ["frontier_systems"]},
            layouts={"landscape": {"paper-api-integration": {"x": 0, "y": 0}}},
            novelty_deltas=(),
            unresolved_gaps=({"id": "gap-api-integration"},),
            opportunity_hypotheses=(),
            experiment_paths=(),
            evidence_coverage=1.0,
            build_receipts=(),
            review_receipts=(
                {
                    "id": "atlas-review-api-integration",
                    "status": "completed_validated",
                },
            ),
            created_at=datetime(2026, 7, 26, tzinfo=timezone.utc),
        )
        atlas_payload = json.dumps(
            atlas.model_dump(mode="json"),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        atlas_sha256 = hashlib.sha256(atlas_payload.encode("utf-8")).hexdigest()
        connection.execute(
            """
            INSERT INTO paper_atlases
              (id, dossier_id, focal_paper_id, privacy_scope, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                atlas.id,
                dossier.id,
                atlas.focal_paper_id,
                atlas.privacy_scope,
                atlas.created_at.isoformat(),
            ),
        )
        connection.execute(
            """
            INSERT INTO paper_atlas_versions
              (id, atlas_id, version, schema_version, payload_json, payload_sha256,
               created_at)
            VALUES ('atlas-version-api-integration', ?, 1, 2, ?, ?, ?)
            """,
            (
                atlas.id,
                atlas_payload,
                atlas_sha256,
                atlas.created_at.isoformat(),
            ),
        )

        connection.execute(
            """
            INSERT INTO experiment_runs
              (id, run_id, analysis_artifact_id, topic_id, status, experiment_type,
               title, plan_json, started_at, finished_at, raw_json)
            VALUES
              ('experiment-api-integration', 'run-api-integration', NULL, ?,
               'executed_passed', 'smoke_test', 'Evidence-bound smoke test',
               ?, '2026-07-26T01:00:00Z', '2026-07-26T01:05:00Z', ?)
            """,
            (
                dossier.primary_topic_id,
                json.dumps({"metric": "grounded_precision"}),
                json.dumps({"evidence_ids": ["evidence-api-integration"]}),
            ),
        )
        connection.execute(
            """
            INSERT INTO result_evaluations
              (id, experiment_run_id, status, metric_json, finding, raw_json, created_at)
            VALUES
              ('evaluation-api-integration', 'experiment-api-integration', 'passed',
               ?, 'Candidate improved grounded precision.', '{}',
               '2026-07-26T01:06:00Z')
            """,
            (json.dumps({"baseline": 0.61, "candidate": 0.78}),),
        )
        connection.execute(
            """
            INSERT INTO experiment_decisions
              (id, experiment_run_id, topic_id, decision_type, status, metric_json,
               rationale, proposal_uri, raw_json, created_at, updated_at)
            VALUES
              ('decision-api-integration', 'experiment-api-integration', ?,
               'keep_proposal', 'proposal', ?,
               'Measured improvement with fixed evidence.', NULL, '{}',
               '2026-07-26T01:07:00Z', '2026-07-26T01:07:00Z')
            """,
            (
                dossier.primary_topic_id,
                json.dumps({"baseline": 0.61, "candidate": 0.78}),
            ),
        )
        dossier_repository.append_event(
            dossier.id,
            event_type="formal_review_completed",
            actor_type="model",
            actor_id="formal-review-critic",
            payload={
                "status": "completed_validated",
                "evidence_ids": ["evidence-api-integration"],
            },
        )
        connection.execute(
            """
            INSERT INTO foresight_operations
              (operation_key, dossier_id, request_sha256, source_snapshot_id,
               source_snapshot_sha256, candidate_sha256, status, forecast_id,
               action_id, completion_event_id, successor_snapshot_id, result_json,
               error_type, created_at, updated_at)
            VALUES
              ('foresight-api-integration', ?, ?, 'snapshot-api-integration', ?,
               ?, 'completed', NULL, NULL, NULL, NULL, ?, NULL,
               '2026-07-26T02:00:00Z', '2026-07-26T02:01:00Z')
            """,
            (
                dossier.id,
                "a" * 64,
                "b" * 64,
                "c" * 64,
                json.dumps(
                    {
                        "critic_status": "pass",
                        "evidence_ids": ["evidence-api-integration"],
                    }
                ),
            ),
        )

        markdown_path = tmp_path / "artifacts" / "dossier-api-integration.md"
        html_path = tmp_path / "artifacts" / "dossier-api-integration.html"
        markdown_path.parent.mkdir(parents=True, exist_ok=True)
        markdown_path.write_text("# API Integration\n", encoding="utf-8")
        html_path.write_text("<h1>API Integration</h1>", encoding="utf-8")
        connection.executemany(
            """
            INSERT INTO artifacts
              (id, run_id, raw_event_id, artifact_type, uri, content_sha256,
               media_type, size_bytes, created_at, raw_json)
            VALUES (?, 'run-api-integration', NULL, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                (
                    "artifact-api-markdown",
                    "report_markdown",
                    str(markdown_path),
                    hashlib.sha256(markdown_path.read_bytes()).hexdigest(),
                    "text/markdown",
                    markdown_path.stat().st_size,
                    "2026-07-26T02:10:00Z",
                    json.dumps({"dossier_id": dossier.id}),
                ),
                (
                    "artifact-api-html",
                    "report_html",
                    str(html_path),
                    hashlib.sha256(html_path.read_bytes()).hexdigest(),
                    "text/html",
                    html_path.stat().st_size,
                    "2026-07-26T02:10:00Z",
                    json.dumps({"dossier_id": dossier.id}),
                ),
            ),
        )
        connection.execute(
            """
            INSERT INTO report_outputs
              (id, run_id, product_id, title, status, markdown_artifact_id,
               html_artifact_id, source_event_ids_json, target_channels_json,
               quality_report_id, created_at, updated_at, raw_json)
            VALUES
              ('report-api-integration', 'run-api-integration', 'research_brief',
               'API Integration Research Brief', 'rendered',
               'artifact-api-markdown', 'artifact-api-html',
               '["event-api-integration"]', '["webui","studyos"]', NULL,
               '2026-07-26T02:10:00Z', '2026-07-26T02:10:00Z', ?)
            """,
            (
                json.dumps(
                    {
                        "dossier_id": dossier.id,
                        "topic_ids": [dossier.primary_topic_id],
                    }
                ),
            ),
        )
        connection.execute(
            """
            INSERT INTO studyos_exports
              (id, run_id, report_output_id, product_id, export_kind, status,
               source_path, target_path, privacy_scope, evidence_ids_json,
               created_at, updated_at, raw_json)
            VALUES
              ('studyos-api-integration', 'run-api-integration',
               'report-api-integration', 'research_brief', 'markdown', 'exported',
               ?, ?, 'private', '["evidence-api-integration"]',
               '2026-07-26T02:11:00Z', '2026-07-26T02:11:00Z', '{}')
            """,
            (
                str(markdown_path),
                str(tmp_path / "StudyOS" / "_Inbox" / "GetInformation" / "API Integration.md"),
            ),
        )

        profiles = ProfileService(connection, dialect="sqlite")
        profiles.register_entity(
            entity_id="person-api-integration",
            entity_type="person",
            display_name="Verified Researcher",
            canonical_url="https://example.org/researcher",
            why_tracked="verified frontier work",
            research_topics=("world models",),
            papers=("Frontier Paper",),
        )
        profiles.add_channel(
            ProfileChannel(
                id="channel-api-integration",
                entity_id="person-api-integration",
                channel_type="official_homepage",
                url="https://example.org/researcher",
                handle=None,
                verification_status="verified",
                evidence_ids=("evidence-api-integration",),
            )
        )
    return (
        context,
        version.document_id,
        dossier.id,
        "person-api-integration",
    )


def test_repository_backend_reads_document_profile_and_dossier(
    tmp_path: Path,
) -> None:
    context, document_id, dossier_id, person_id = _seed_runtime(tmp_path)
    client = TestClient(create_app(context))

    assert client.get("/readyz").status_code == 200

    document = client.get(f"/api/v1/sources/documents/{document_id}")
    assert document.status_code == 200
    assert document.json()["clean_content"].startswith("# Frontier Paper")
    assert document.json()["provenance"]["rights_basis"] == "public_reference"

    profile = client.get(f"/api/v1/profiles/people/{person_id}")
    assert profile.status_code == 200
    assert profile.json()["identity"]["display_name"] == "Verified Researcher"
    assert profile.json()["channels"][0]["verification_status"] == "verified"
    with sqlite3.connect(context.runtime_state_db) as connection:
        canonical_identity = connection.execute(
            "SELECT canonical_identity FROM entity_profiles_v2 WHERE entity_id = ?",
            (person_id,),
        ).fetchone()[0]
    assert canonical_identity == 0

    dossier = client.get(f"/api/v1/dossiers/{dossier_id}")
    assert dossier.status_code == 200
    payload = dossier.json()
    assert payload["summary"]["title"] == "API Integration"
    assert payload["_meta"]["status"] == "ok"
    assert payload["paper_atlas"]["status"] == "ok"
    assert payload["paper_atlas"]["data"]["atlas_id"] == "atlas-api-integration"
    assert payload["graph"]["status"] == "ok"
    assert {node["id"] for node in payload["graph"]["nodes"]} == {
        "entity-api-researcher",
        "entity-api-lab",
    }
    assert payload["graph"]["edges"][0]["edge_type"] == "works_at"
    assert payload["experiments"]["status"] == "ok"
    assert payload["experiments"]["items"][0]["evaluation"]["status"] == "passed"
    assert (
        payload["experiments"]["items"][0]["decision"]["decision_type"]
        == "keep_proposal"
    )
    assert payload["review_history"]["status"] == "ok"
    assert {
        item["kind"] for item in payload["review_history"]["items"]
    } >= {"dossier_event", "foresight_operation", "paper_atlas_review"}
    assert payload["outputs"]["status"] == "ok"
    assert payload["outputs"]["items"][0]["product_id"] == "research_brief"
    assert payload["outputs"]["items"][0]["markdown"]["uri"] == str(
        tmp_path / "artifacts" / "dossier-api-integration.md"
    )
    assert payload["outputs"]["items"][0]["studyos_exports"][0]["status"] == "exported"


def test_missing_runtime_database_is_truthfully_not_ready(tmp_path: Path) -> None:
    context = RuntimeContext.for_test(tmp_path / "runtime", repo_root=tmp_path / "repo")
    client = TestClient(create_app(context))

    health = client.get("/healthz")
    readiness = client.get("/readyz")

    assert health.status_code == 200
    assert health.json()["status"] == "degraded"
    assert readiness.status_code == 503
    assert readiness.json()["status"] == "not_ready"

    document = client.get("/api/v1/sources/documents/missing-document")
    assert document.status_code == 200
    assert document.json()["clean_content"] is None
    assert document.json()["versions"] == []
    assert document.json()["_meta"]["status"] == "unavailable"
