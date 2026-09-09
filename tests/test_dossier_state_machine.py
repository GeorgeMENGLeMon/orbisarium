from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from getinfo.dossiers.models import DossierStatus, ResearchReceipt
from getinfo.dossiers.service import DossierService
from getinfo.dossiers.sqlite_repository import SQLiteDossierRepository
from getinfo.dossiers.state_machine import (
    InvalidDossierTransition,
    validate_completion,
    validate_transition,
)
from getinfo.storage.sqlite_capsule import init_sqlite


@pytest.mark.parametrize(
    ("source", "target"),
    [
        ("candidate", "grounding"),
        ("grounding", "investigating"),
        ("investigating", "researched_with_gaps"),
        ("investigating", "researched_validated"),
        ("researched_validated", "experimenting"),
        ("experimenting", "active_program"),
        ("active_program", "superseded"),
    ],
)
def test_allowed_dossier_transitions(source: str, target: str) -> None:
    assert validate_transition(source, target).allowed


def test_invalid_transition_is_rejected() -> None:
    decision = validate_transition("candidate", "active_program")

    assert decision.allowed is False
    assert "candidate" in decision.reason


def test_model_fallback_cannot_complete_research() -> None:
    receipt = ResearchReceipt(
        model_status="fallback",
        independent_source_count=1,
    )

    decision = validate_completion(receipt)

    assert decision.allowed is False
    assert decision.target_status == DossierStatus.BLOCKED_MODEL_UNAVAILABLE


def test_one_source_or_zero_evidence_gain_stays_researched_with_gaps() -> None:
    receipt = ResearchReceipt(
        model_status="pass",
        independent_source_count=1,
        evidence_gain=0,
        synthesis_status="pass",
        critic_status="pass",
    )

    decision = validate_completion(receipt)

    assert decision.allowed is False
    assert decision.target_status == DossierStatus.RESEARCHED_WITH_GAPS
    assert "independent_source_count" in decision.reasons
    assert "evidence_gain" in decision.reasons


def test_grounded_research_receipt_can_complete_validated() -> None:
    receipt = ResearchReceipt(
        model_status="pass",
        independent_source_count=4,
        evidence_gain=7,
        synthesis_status="pass",
        critic_status="pass",
    )

    decision = validate_completion(receipt)

    assert decision.allowed is True
    assert decision.target_status == DossierStatus.RESEARCHED_VALIDATED
    assert decision.reasons == ()


def test_service_requires_completion_receipt_for_validated_transition(
    tmp_path: Path,
) -> None:
    database = init_sqlite(tmp_path / "dossiers.sqlite")
    connection = sqlite3.connect(database)
    repository = SQLiteDossierRepository(connection)
    service = DossierService(repository)
    dossier = service.create(
        slug="validated-gate",
        title="Validated gate",
        thesis="A validated dossier must have a truthful research receipt.",
    )
    service.transition(dossier.id, DossierStatus.GROUNDING)
    service.transition(dossier.id, DossierStatus.INVESTIGATING)

    with pytest.raises(InvalidDossierTransition, match="research receipt"):
        service.transition(dossier.id, DossierStatus.RESEARCHED_VALIDATED)

    receipt = ResearchReceipt(
        model_status="pass",
        independent_source_count=3,
        evidence_gain=2,
        synthesis_status="pass",
        critic_status="pass",
    )
    validated = service.transition(
        dossier.id,
        DossierStatus.RESEARCHED_VALIDATED,
        research_receipt=receipt,
    )
    assert validated.status == DossierStatus.RESEARCHED_VALIDATED
    connection.close()


def test_service_preserves_failed_completion_receipt_in_audit_stream(
    tmp_path: Path,
) -> None:
    database = init_sqlite(tmp_path / "dossiers.sqlite")
    connection = sqlite3.connect(database)
    repository = SQLiteDossierRepository(connection)
    service = DossierService(repository)
    dossier = service.create(
        slug="fallback-receipt",
        title="Fallback receipt",
        thesis="A fallback model must remain visible in the audit trail.",
    )
    service.transition(dossier.id, DossierStatus.GROUNDING)
    service.transition(dossier.id, DossierStatus.INVESTIGATING)
    receipt = ResearchReceipt(
        model_status="fallback",
        independent_source_count=1,
        evidence_gain=0,
    )

    blocked = service.complete_research(dossier.id, receipt)

    assert blocked.status == DossierStatus.BLOCKED_MODEL_UNAVAILABLE
    completion_event = repository.list_events(dossier.id)[-1]
    assert completion_event.payload["research_receipt"]["model_status"] == "fallback"
    assert completion_event.payload["completion_reasons"] == ["model_status"]
    connection.close()
