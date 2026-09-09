from __future__ import annotations

import importlib

import pytest


def corroboration_module():
    try:
        return importlib.import_module("getinfo.paper_atlas.source_corroboration")
    except ModuleNotFoundError as exc:
        pytest.fail(f"Task 4 source corroboration is missing: {exc}")


def _provenance(module, evidence_id: str, group: str, work: str):
    return module.EvidenceProvenance(
        evidence_id=evidence_id,
        evidence_receipt_sha256=(evidence_id[-1] or "a") * 64,
        source_document_id=f"doc-{evidence_id}",
        document_chunk_id=f"chunk-{evidence_id}",
        source_content_sha256="b" * 64,
        canonical_source_id=f"source-{evidence_id}",
        canonical_work_id=work,
        independence_group=group,
        source_family="primary_research",
        source_identity_sha256="c" * 64,
        counts_as_independent=True,
    )


def test_claimless_padding_has_zero_eligible_claims() -> None:
    module = corroboration_module()
    report = module.evaluate_corroboration(
        claims=(),
        provenance_by_evidence={
            "ev-a": _provenance(module, "ev-a", "group-a", "work-a"),
            "ev-b": _provenance(module, "ev-b", "group-b", "work-b"),
        },
    )
    assert report.eligible_claim_count == 0
    assert report.source_independence_count == 0


def test_mirror_repost_alias_and_shared_upstream_collapse() -> None:
    module = corroboration_module()
    claim = module.CorroboratedClaim(
        claim_sha256="d" * 64,
        evidence_ids=("ev-a", "ev-b"),
    )
    report = module.evaluate_corroboration(
        claims=(claim,),
        provenance_by_evidence={
            "ev-a": _provenance(module, "ev-a", "owner-a", "same-work"),
            "ev-b": _provenance(module, "ev-b", "owner-b", "same-work"),
        },
    )
    assert report.source_independence_count == 1


def test_two_verified_claim_local_sources_count_two() -> None:
    module = corroboration_module()
    claim = module.CorroboratedClaim(
        claim_sha256="d" * 64,
        evidence_ids=("ev-a", "ev-b"),
    )
    report = module.evaluate_corroboration(
        claims=(claim,),
        provenance_by_evidence={
            "ev-a": _provenance(module, "ev-a", "owner-a", "work-a"),
            "ev-b": _provenance(module, "ev-b", "owner-b", "work-b"),
        },
    )
    assert report.source_independence_count == 2
