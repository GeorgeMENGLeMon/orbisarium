from __future__ import annotations

import importlib

import pytest
from pydantic import ValidationError


def dependencies():
    try:
        return importlib.import_module("getinfo.paper_atlas.dependencies")
    except ModuleNotFoundError as exc:
        pytest.fail(f"Task 4 dependency authority is missing: {exc}")


def test_build_request_accepts_selectors_not_self_asserted_hashes() -> None:
    module = dependencies()
    request = module.PaperAtlasBuildRequest(
        dossier_id="dossier-a",
        focal_paper_id="paper-a",
        seed=module.PaperAtlasSeedRef(atlas_id="atlas-a"),
        analysis_outputs=tuple(
            module.PaperAtlasAnalysisOutputRef(kind=kind, output_id=f"out-{kind}")
            for kind in module.PaperAtlasAnalysisOutputKind
        ),
        critical_evidence=(
            module.CriticalEvidenceSelector(
                role="abstract_problem", evidence_id="ev-abstract"
            ),
            module.CriticalEvidenceSelector(
                role="method_architecture", evidence_id="ev-method"
            ),
            module.CriticalEvidenceSelector(
                role="evaluation_results", evidence_id="ev-results"
            ),
            module.CriticalEvidenceSelector(
                role="limitations",
                negative_investigation_receipt_id="investigation-1",
            ),
        ),
    )
    dumped = request.model_dump(mode="json")
    assert "artifact_sha256" not in str(dumped)
    assert "status" not in str(dumped)
    with pytest.raises(ValidationError):
        module.PaperAtlasAnalysisOutputRef.model_validate(
            {
                "kind": "relations",
                "output_id": "out-relations",
                "payload_sha256": "a" * 64,
            }
        )


def test_critical_selector_requires_exactly_one_authoritative_lookup() -> None:
    module = dependencies()
    with pytest.raises(ValidationError):
        module.CriticalEvidenceSelector(
            role="limitations",
            evidence_id="ev-limitations",
            negative_investigation_receipt_id="investigation-1",
        )
    with pytest.raises(ValidationError):
        module.CriticalEvidenceSelector(role="limitations")
