from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from getinfo.api.app import create_app
from getinfo.dossiers.models import DossierStatus, ResearchDossier
from getinfo.dossiers.sqlite_repository import SQLiteDossierRepository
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
        SQLiteDossierRepository(connection).create(dossier)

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
    assert dossier.json()["summary"]["title"] == "API Integration"
    assert dossier.json()["experiments"]["status"] == "degraded"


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
