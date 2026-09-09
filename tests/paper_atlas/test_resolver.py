from __future__ import annotations

import json
from pathlib import Path
from difflib import SequenceMatcher as RealSequenceMatcher

import getinfo.paper_atlas.resolver as resolver_module
import pytest
from getinfo.paper_atlas.resolver import PaperIdentityResolver


FIXTURES = Path(__file__).parents[1] / "fixtures" / "paper_atlas"


def _record(**overrides: object) -> dict[str, object]:
    value: dict[str, object] = {
        "record_id": "record-a",
        "source": "official",
        "title": "A Reliable Research Agent",
        "authors": ["Ada Example", "Bo Researcher"],
        "publication_date": "2024-01-03",
        "external_ids": {"arxiv": "2401.01234v1"},
        "evidence_ids": ["ev-a"],
        "dossier_id": "dossier-paper",
        "privacy_scope": "public",
    }
    value.update(overrides)
    return value


def _identity_evidence(
    records: list[dict[str, object]],
    **overrides: object,
) -> list[dict[str, object]]:
    receipts: list[dict[str, object]] = []
    for record in records:
        record_id = str(record["record_id"])
        for evidence_id in record.get("evidence_ids", []):
            receipt: dict[str, object] = {
                "id": evidence_id,
                "dossier_id": record.get("dossier_id", "dossier-paper"),
                "privacy_scope": record.get("privacy_scope", "public"),
                "kind": "paper_record",
                "authorized": True,
                "authorization_scope": "identity",
                "subject_id": record_id,
                "object_id": record_id,
                "predicate": "paper_identity",
                "source_span": f"record:{record_id}",
            }
            receipt.update(overrides)
            receipts.append(receipt)
    return receipts


def _resolve(
    records: list[dict[str, object]],
    **kwargs: object,
):
    return PaperIdentityResolver().resolve(
        records,
        evidence=_identity_evidence(records),
        **kwargs,
    )


def test_arxiv_doi_and_openalex_records_resolve_to_one_paper() -> None:
    records = json.loads((FIXTURES / "identity_sources.json").read_text())

    result = _resolve(
        records,
        dossier_id="dossier-paper",
        privacy_scope="public",
    )

    assert len(result.canonical_papers) == 1
    paper = result.canonical_papers[0]
    assert dict(paper.external_ids) == {
        "arxiv": "2401.01234",
        "doi": "10.1000/example",
        "openalex": "W123",
    }
    assert paper.version_history == ("2401.01234v1", "2401.01234v2")
    assert set(paper.source_record_ids) == {
        "arxiv-v1",
        "openalex-bridge",
        "publisher-doi",
    }


def test_arxiv_versions_share_identity_and_preserve_version_history() -> None:
    records = [
        _record(record_id="v1", external_ids={"arxiv": "2401.01234v1"}),
        _record(
            record_id="v3",
            external_ids={"arxiv": "arXiv:2401.01234v3"},
            evidence_ids=["ev-v3"],
        ),
    ]

    result = _resolve(
        records,
        dossier_id="dossier-paper",
        privacy_scope="public",
    )

    assert len(result.canonical_papers) == 1
    assert result.canonical_papers[0].version_history == (
        "2401.01234v1",
        "2401.01234v3",
    )


def test_fuzzy_title_alone_creates_alias_candidate_without_merge() -> None:
    records = [
        _record(record_id="a", external_ids={"doi": "10.1/a"}),
        _record(
            record_id="b",
            title="A Reliable Research Agent System",
            authors=["Different Author"],
            publication_date="2025-01-03",
            external_ids={"doi": "10.1/b"},
            evidence_ids=["ev-b"],
        ),
    ]

    result = _resolve(records)

    assert len(result.canonical_papers) == 2
    assert len(result.alias_candidates) == 1
    assert result.alias_candidates[0].status == "candidate"
    assert "fuzzy_title_only" in result.alias_candidates[0].reasons


def test_hard_identifier_conflict_remains_unresolved() -> None:
    records = [
        _record(
            record_id="a",
            external_ids={"arxiv": "2401.01234v1", "doi": "10.1/a"},
        ),
        _record(
            record_id="b",
            external_ids={"arxiv": "2401.01234v2", "doi": "10.1/b"},
            evidence_ids=["ev-b"],
        ),
    ]

    result = _resolve(records)

    assert result.canonical_papers == ()
    assert {item.record_id for item in result.unresolved_records} == {"a", "b"}
    assert all("conflicting_doi" in item.reasons for item in result.unresolved_records)


def test_exact_title_with_incompatible_authors_or_year_does_not_merge() -> None:
    records = [
        _record(record_id="a", external_ids={}),
        _record(
            record_id="b",
            authors=["Different Author"],
            publication_date="2026-01-03",
            external_ids={},
            evidence_ids=["ev-b"],
        ),
    ]

    result = _resolve(records)

    assert len(result.canonical_papers) == 2
    assert any(
        "exact_title_incompatible_authors_or_year" in item.reasons
        for item in result.alias_candidates
    )


def test_generated_or_cross_dossier_evidence_cannot_establish_identity() -> None:
    records = [
        _record(record_id="good"),
        _record(
            record_id="generated",
            external_ids={"arxiv": "2401.01234v2"},
            evidence_ids=["generated:diagram-1"],
        ),
        _record(
            record_id="other",
            dossier_id="other-dossier",
            external_ids={"arxiv": "2401.01234v3"},
            evidence_ids=["ev-other"],
        ),
    ]

    evidence = _identity_evidence(records)
    evidence[1]["kind"] = "generated_asset"
    result = PaperIdentityResolver().resolve(
        records,
        evidence=evidence,
        dossier_id="dossier-paper",
        privacy_scope="public",
    )

    assert len(result.canonical_papers) == 1
    assert {item.record_id for item in result.unresolved_records} == {
        "generated",
        "other",
    }


def test_identity_result_is_deterministic_across_input_order() -> None:
    records = json.loads((FIXTURES / "identity_sources.json").read_text())
    evidence = _identity_evidence(records)
    resolver = PaperIdentityResolver()

    forward = resolver.resolve(records, evidence=evidence)
    reverse = resolver.resolve(
        list(reversed(records)),
        evidence=list(reversed(evidence)),
    )

    assert forward.result_sha256 == reverse.result_sha256
    assert forward.model_dump(mode="json") == reverse.model_dump(mode="json")


def test_mixed_dossiers_require_explicit_resolution_scope() -> None:
    records = [
        _record(record_id="local"),
        _record(
            record_id="other",
            dossier_id="other-dossier",
            evidence_ids=["ev-other"],
        ),
    ]

    evidence = _identity_evidence(records)
    unresolved = PaperIdentityResolver().resolve(records, evidence=evidence)
    scoped = PaperIdentityResolver().resolve(
        records,
        evidence=evidence,
        dossier_id="dossier-paper",
        privacy_scope="public",
    )

    assert unresolved.canonical_papers == ()
    assert all(
        item.reasons == ("mixed_scope_requires_explicit_target",)
        for item in unresolved.unresolved_records
    )
    assert len(scoped.canonical_papers) == 1
    assert scoped.unresolved_records[0].record_id == "other"


def test_alias_candidate_generation_blocks_before_fuzzy_comparison(
    monkeypatch,
) -> None:
    calls = 0

    def counting_matcher(*args, **kwargs):
        nonlocal calls
        calls += 1
        return RealSequenceMatcher(*args, **kwargs)

    monkeypatch.setattr(resolver_module, "SequenceMatcher", counting_matcher)
    records = [
        _record(
            record_id=f"record-{index:04d}",
            title=f"Research Paper UniqueToken{index:04d}",
            external_ids={"doi": f"10.1/{index:04d}"},
            evidence_ids=[f"ev-{index:04d}"],
        )
        for index in range(500)
    ]

    result = _resolve(records)

    assert len(result.canonical_papers) == 500
    assert calls < 20


def test_identity_requires_authoritative_bound_receipt_not_id_prefix() -> None:
    records = [_record(record_id="generated", evidence_ids=["ev-opaque"])]
    evidence = _identity_evidence(records)
    evidence[0].update(
        kind="generated_asset",
        authorized=False,
        authorization_scope="lineage",
        subject_id="different-record",
        object_id="different-object",
        predicate="summarizes",
        source_span="",
    )

    result = PaperIdentityResolver().resolve(records, evidence=evidence)

    assert result.canonical_papers == ()
    reasons = result.unresolved_records[0].reasons
    assert "generated_evidence:ev-opaque" in reasons
    assert "unauthorized_evidence:ev-opaque" in reasons
    assert "authorization_scope_mismatch:ev-opaque" in reasons
    assert "evidence_subject_mismatch:ev-opaque" in reasons
    assert "evidence_object_mismatch:ev-opaque" in reasons
    assert "evidence_predicate_mismatch:ev-opaque" in reasons
    assert "evidence_source_span_missing:ev-opaque" in reasons


def test_same_hard_id_with_incompatible_authors_or_year_fails_closed() -> None:
    records = [
        _record(record_id="a", external_ids={"doi": "10.1/same"}),
        _record(
            record_id="b",
            authors=["Mallory Poison"],
            publication_date="2035-01-01",
            external_ids={"doi": "https://doi.org/10.1/same"},
            evidence_ids=["ev-b"],
        ),
    ]

    result = _resolve(records)

    assert result.canonical_papers == ()
    reasons = {reason for item in result.unresolved_records for reason in item.reasons}
    assert "incompatible_authorship" in reasons
    assert "incompatible_publication_dates" in reasons


def test_incremental_enrichment_keeps_prior_canonical_id_and_records_redirects() -> None:
    initial = [_record(record_id="arxiv", external_ids={"arxiv": "2401.01234v1"})]
    before = _resolve(initial).canonical_papers[0]
    enriched = [
        *initial,
        _record(
            record_id="bridge",
            external_ids={
                "arxiv": "2401.01234v2",
                "doi": "10.1/new-doi",
            },
            evidence_ids=["ev-bridge"],
        ),
    ]

    after = _resolve(
        enriched,
        prior_identities=[before.model_dump(mode="json")],
    )

    assert after.canonical_papers[0].paper_id == before.paper_id
    assert dict(after.canonical_papers[0].external_ids)["doi"] == "10.1/new-doi"
    assert after.identity_redirects == ()


def test_multiple_prior_identities_require_explicit_alias_redirect() -> None:
    arxiv = _resolve(
        [_record(record_id="arxiv", external_ids={"arxiv": "2401.01234"})]
    ).canonical_papers[0]
    doi_record = _record(
        record_id="doi",
        external_ids={"doi": "10.1/example"},
        evidence_ids=["ev-doi"],
    )
    doi = _resolve([doi_record]).canonical_papers[0]
    bridge = [
        _record(
            record_id="bridge",
            external_ids={
                "arxiv": "2401.01234",
                "doi": "10.1/example",
            },
            evidence_ids=["ev-bridge"],
        )
    ]
    evidence = _identity_evidence(bridge)

    blocked = PaperIdentityResolver().resolve(
        bridge,
        evidence=evidence,
        prior_identities=[
            arxiv.model_dump(mode="json"),
            doi.model_dump(mode="json"),
        ],
    )
    redirected = PaperIdentityResolver().resolve(
        bridge,
        evidence=evidence,
        prior_identities=[
            arxiv.model_dump(mode="json"),
            doi.model_dump(mode="json"),
        ],
        identity_redirects={doi.paper_id: arxiv.paper_id},
    )

    assert blocked.canonical_papers == ()
    assert "multiple_prior_identities_require_redirect" in blocked.unresolved_records[0].reasons
    assert redirected.canonical_papers[0].paper_id == arxiv.paper_id
    assert redirected.identity_redirects == ((doi.paper_id, arxiv.paper_id),)


def test_common_external_identifier_forms_canonicalize() -> None:
    records = [
        _record(
            record_id="raw",
            external_ids={
                "doi": "10.1000/ABC",
                "openreview": "forum-id",
                "openalex": "W123",
                "arxiv": "hep-th/9901001v1",
            },
        ),
        _record(
            record_id="urls",
            external_ids={
                "doi": "https://doi.org/10.1000/abc.?utm_source=x",
                "openreview": "https://openreview.net/forum?id=forum-id&utm=x",
                "openalex": "https://api.openalex.org/works/w123?select=id",
                "arxiv": "https://arxiv.org/pdf/hep-th/9901001v2.pdf?download=1",
            },
            evidence_ids=["ev-urls"],
        ),
    ]

    result = _resolve(records)

    assert len(result.canonical_papers) == 1
    assert dict(result.canonical_papers[0].external_ids) == {
        "arxiv": "hep-th/9901001",
        "doi": "10.1000/abc",
        "openalex": "W123",
        "openreview": "forum-id",
    }


def test_duplicate_record_or_evidence_ids_are_rejected() -> None:
    records = [
        _record(record_id="dup"),
        _record(
            record_id="dup",
            external_ids={"openalex": "W2"},
            evidence_ids=["ev-b"],
        ),
    ]
    with pytest.raises(ValueError, match="duplicate record id"):
        _resolve(records)

    single = [_record()]
    evidence = _identity_evidence(single)
    with pytest.raises(ValueError, match="duplicate evidence id"):
        PaperIdentityResolver().resolve(
            single,
            evidence=[*evidence, dict(evidence[0])],
        )


def test_unknown_privacy_scope_fails_closed() -> None:
    records = [_record(privacy_scope="publci")]
    evidence = _identity_evidence(records)
    evidence[0]["privacy_scope"] = "public"

    result = PaperIdentityResolver().resolve(records, evidence=evidence)

    assert result.canonical_papers == ()
    assert result.unresolved_records[0].reasons == (
        "invalid_source_record:ValueError",
    )
