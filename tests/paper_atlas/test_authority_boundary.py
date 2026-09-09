from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import pytest

from getinfo.paper_atlas.authority import (
    require_repository_paper_authority,
)
from getinfo.paper_atlas.integrity import InMemoryEvidenceAuthority
from getinfo.paper_atlas.lineage import LineageBuilder
from getinfo.paper_atlas.method_anatomy import (
    MethodAnatomyExtractor,
    NoveltyAnalyzer,
)
from getinfo.paper_atlas.opportunities import OpportunityAnalyzer
from getinfo.paper_atlas.relations import RelationMiner
from getinfo.paper_atlas.resolver import PaperIdentityResolver
from tests.paper_atlas.authority_test_support import AuthorityHarness


class DuckTypedAuthority:
    issuer_id = "untrusted-duck"
    repository_backed = True

    def get_receipt(self, evidence_id: str) -> None:
        return None

    def assign(self, claim: object) -> object:
        raise AssertionError("untrusted authority must never be called")

    def get_identity_receipt(
        self,
        paper_id: str,
        *,
        dossier_id: str,
        privacy_scope: str,
    ) -> None:
        return None

    def issue_derived_receipt(self, **kwargs: object) -> object:
        raise AssertionError("untrusted authority must never be called")


def _identity_record() -> dict[str, object]:
    return {
        "record_id": "record-a",
        "source": "fixture",
        "title": "Repository Authority Boundary",
        "authors": ["Ada Example"],
        "publication_date": "2026-07-27",
        "external_ids": {"doi": "10.5555/authority-boundary"},
        "evidence_ids": ["identity-a"],
        "dossier_id": "dossier-paper",
        "privacy_scope": "public",
    }


def _self_attested_identity_receipt() -> dict[str, object]:
    return {
        "id": "identity-a",
        "issuer_id": "caller",
        "dossier_id": "dossier-paper",
        "privacy_scope": "public",
        "kind": "paper_record",
        "authorized": True,
        "authorization_scope": "identity",
        "subject_id": "record-a",
        "object_id": "record-a",
        "predicate": "paper_identity",
        "source_span": "caller supplied paper record",
        "claim_sha256": "a" * 64,
    }


def _lineage_inputs() -> tuple[
    list[dict[str, object]],
    list[dict[str, object]],
]:
    return (
        [
            {"paper_id": "focus", "publication_date": "2026-01-01"},
            {"paper_id": "parent", "publication_date": "2025-01-01"},
        ],
        [
            {
                "relation_id": "rel-a",
                "source_id": "focus",
                "target_id": "parent",
                "relation": "cites",
                "evidence_ids": ["lineage-a"],
            }
        ],
    )


@pytest.mark.parametrize(
    "factory",
    [
        lambda fake: PaperIdentityResolver(authority=fake),
        lambda fake: MethodAnatomyExtractor(authority=fake),
        lambda fake: NoveltyAnalyzer(authority=fake),
        lambda fake: RelationMiner(authority=fake),
        lambda fake: OpportunityAnalyzer(authority=fake),
    ],
)
def test_duck_typed_authority_cannot_cross_production_entry_points(
    factory: Any,
) -> None:
    with pytest.raises(TypeError, match="repository authority attestation"):
        factory(DuckTypedAuthority())


def test_resolver_rejects_untrusted_in_memory_evidence_override() -> None:
    harness = AuthorityHarness()
    try:
        resolver = PaperIdentityResolver(authority=harness.authority)
        with pytest.raises(TypeError, match="repository authority attestation"):
            resolver.resolve(
                [_identity_record()],
                evidence=InMemoryEvidenceAuthority(
                    [_self_attested_identity_receipt()]
                ),
            )
    finally:
        harness.close()


def test_lineage_rejects_raw_mapping_and_untrusted_in_memory_authority() -> None:
    papers, relations = _lineage_inputs()
    receipt: Mapping[str, object] = {
        "id": "lineage-a",
        "issuer_id": "caller",
        "dossier_id": "dossier-paper",
        "privacy_scope": "public",
        "kind": "citation_record",
        "authorized": True,
        "authorization_scope": "lineage",
        "subject_id": "focus",
        "object_id": "parent",
        "predicate": "cites",
        "source_span": "focus cites parent",
        "claim_sha256": "b" * 64,
    }

    with pytest.raises(TypeError, match="repository authority attestation"):
        LineageBuilder().build(
            "focus",
            papers,
            relations,
            [receipt],
            dossier_id="dossier-paper",
            privacy_scope="public",
        )
    with pytest.raises(TypeError, match="repository authority attestation"):
        LineageBuilder().build(
            "focus",
            papers,
            relations,
            InMemoryEvidenceAuthority([receipt]),
            dossier_id="dossier-paper",
            privacy_scope="public",
        )


def test_real_repository_fixture_is_explicitly_accepted() -> None:
    harness = AuthorityHarness()
    try:
        authority = require_repository_paper_authority(harness.authority)

        assert authority is harness.authority
        assert authority.repository_attestation.issuer_id == authority.issuer_id
        MethodAnatomyExtractor(authority=authority)
        NoveltyAnalyzer(authority=authority)
        RelationMiner(authority=authority)
        OpportunityAnalyzer(authority=authority)
        PaperIdentityResolver(authority=authority)
    finally:
        harness.close()


def test_attestation_cannot_be_replayed_across_repository_instances() -> None:
    first = AuthorityHarness()
    second = AuthorityHarness()
    try:
        second.authority._repository_attestation = (  # type: ignore[attr-defined]
            first.authority.repository_attestation
        )

        with pytest.raises(
            TypeError,
            match="repository authority attestation",
        ):
            require_repository_paper_authority(second.authority)
    finally:
        first.close()
        second.close()


@pytest.mark.parametrize(
    "factory",
    [
        lambda: MethodAnatomyExtractor(),
        lambda: NoveltyAnalyzer(),
        lambda: RelationMiner(),
        lambda: OpportunityAnalyzer(),
    ],
)
def test_authority_reference_cannot_be_swapped_after_construction(
    factory: Any,
) -> None:
    component = factory()

    with pytest.raises(AttributeError):
        component.authority = DuckTypedAuthority()


def test_resolver_revalidates_attestation_at_each_operation() -> None:
    harness = AuthorityHarness()
    try:
        resolver = PaperIdentityResolver(authority=harness.authority)
        harness.authority._repository_attestation = (  # type: ignore[attr-defined]
            harness.authority.repository_attestation.model_copy(
                update={"issuer_id": "tampered-after-construction"}
            )
        )

        with pytest.raises(TypeError, match="repository authority attestation"):
            resolver.resolve([])
    finally:
        harness.close()
