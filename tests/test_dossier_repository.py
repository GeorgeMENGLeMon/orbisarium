from __future__ import annotations

import os
import sqlite3
import uuid
from dataclasses import replace
from pathlib import Path

import pytest

from getinfo.dossiers.models import DossierStatus, ResearchDossier
from getinfo.dossiers.postgres_repository import PostgresDossierRepository
from getinfo.dossiers.repository import ConcurrentDossierUpdate
from getinfo.dossiers.service import DossierService
from getinfo.dossiers.sqlite_repository import SQLiteDossierRepository
from getinfo.storage.migration_runner import apply_migrations
from getinfo.storage.sqlite_capsule import init_sqlite


def _exercise_repository(repository) -> None:
    service = DossierService(repository)
    dossier = service.create(
        slug="world-model-program",
        title="World Model Program",
        thesis="Interactive world models may become a reusable autonomy substrate.",
        priority="p0",
        privacy_scope="private",
        primary_topic_id="topic_world_models",
    )
    assert repository.get(dossier.id) == dossier
    assert repository.get_by_slug("world-model-program") == dossier

    updated = repository.update(
        replace(
            dossier,
            title="World Model Research Program",
            version=dossier.version + 1,
        ),
        expected_version=dossier.version,
    )
    assert updated.version == 2
    with pytest.raises(ConcurrentDossierUpdate):
        repository.update(
            replace(updated, title="Stale update", version=3),
            expected_version=1,
        )

    evidence = service.attach_evidence(
        dossier.id,
        evidence_id="chunk_world_model_001",
        evidence_type="document_chunk",
        ref_type="source_document",
        ref_id="doc_world_model_001",
        relation_type="supports",
        claim_type="fact",
        confidence=0.94,
        privacy_scope="public",
    )
    duplicate = service.attach_evidence(
        dossier.id,
        evidence_id="chunk_world_model_001",
        evidence_type="document_chunk",
        ref_type="source_document",
        ref_id="doc_world_model_001",
        relation_type="supports",
        claim_type="fact",
        confidence=0.94,
        privacy_scope="public",
    )
    assert duplicate.id == evidence.id

    question = service.record_question(
        dossier.id,
        question_text="Which controllability metric separates a world model from video prediction?",
        priority="p0",
    )
    with pytest.raises(ValueError, match="unknown evidence"):
        service.record_claim(
            dossier.id,
            question_id=question.id,
            statement="This claim points to evidence that is not in the dossier.",
            claim_type="inference",
            confidence=0.2,
            evidence_ids=("missing_chunk",),
        )
    claim = service.record_claim(
        dossier.id,
        question_id=question.id,
        statement="Intervention consistency is required for controllable rollout evaluation.",
        claim_type="inference",
        confidence=0.71,
        evidence_ids=(evidence.evidence_id,),
    )
    assert claim.question_id == question.id

    events = repository.list_events(dossier.id)
    assert [event.sequence_no for event in events] == list(
        range(1, len(events) + 1)
    )
    assert events[0].event_type == "dossier.created"
    assert {event.event_type for event in events} >= {
        "dossier.created",
        "dossier.evidence_attached",
        "dossier.question_recorded",
        "dossier.claim_recorded",
    }

    snapshot = service.snapshot(dossier.id)
    assert snapshot.dossier_id == dossier.id
    assert snapshot.dossier_version == repository.get(dossier.id).version
    assert snapshot.event_sequence_no == events[-1].sequence_no
    assert snapshot.content_sha256 and len(snapshot.content_sha256) == 64
    assert snapshot.snapshot["dossier"]["slug"] == "world-model-program"
    assert len(snapshot.snapshot["evidence"]) == 1
    assert len(snapshot.snapshot["questions"]) == 1
    assert len(snapshot.snapshot["claims"]) == 1
    assert repository.latest_snapshot(dossier.id) == snapshot


def test_sqlite_repository_contract(tmp_path: Path) -> None:
    database = init_sqlite(tmp_path / "dossiers.sqlite")
    connection = sqlite3.connect(database)
    try:
        _exercise_repository(SQLiteDossierRepository(connection))
    finally:
        connection.close()


def test_postgres_repository_contract_when_configured() -> None:
    database_url = os.environ.get("GETINFO_TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("GETINFO_TEST_DATABASE_URL is not configured")
    psycopg = pytest.importorskip("psycopg")
    schema_name = f"getinfo_repository_test_{uuid.uuid4().hex[:12]}"
    connection = psycopg.connect(database_url)
    try:
        with connection.cursor() as cursor:
            cursor.execute(f'CREATE SCHEMA "{schema_name}"')
            cursor.execute(f'SET search_path TO "{schema_name}"')
        connection.commit()
        apply_migrations(connection)
        _exercise_repository(PostgresDossierRepository(connection))
    finally:
        connection.rollback()
        with connection.cursor() as cursor:
            cursor.execute(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE')
        connection.commit()
        connection.close()
