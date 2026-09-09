from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from difflib import SequenceMatcher as RealSequenceMatcher

import getinfo.paper_atlas.resolver as resolver_module
import pytest
from getinfo.paper_atlas.integrity import (
    InMemoryEvidenceAuthority,
    canonical_json,
    content_sha256,
    hmac_sha256,
)
from getinfo.paper_atlas.resolver import (
    IdentityAuthorityIntegrityError,
    PaperIdentityResolver,
    SQLitePaperIdentityAuthority,
    paper_identity_claim_payload,
    paper_identity_claim_sha256,
)
from tests.paper_atlas.authority_test_support import store_test_receipts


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
            try:
                claim_payload = paper_identity_claim_payload(record)
                claim_sha256 = paper_identity_claim_sha256(record)
            except ValueError:
                claim_payload = {}
                claim_sha256 = "0" * 64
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
                "claim_payload": claim_payload,
                "claim_sha256": claim_sha256,
            }
            receipt.update(overrides)
            receipts.append(receipt)
    return receipts


def _resolve(
    records: list[dict[str, object]],
    *,
    resolver: PaperIdentityResolver | None = None,
    **kwargs: object,
):
    active_resolver = resolver or PaperIdentityResolver(
        identity_authority=SQLitePaperIdentityAuthority(
            sqlite3.connect(":memory:"),
            signing_key=b"paper-atlas-test-authority",
        )
    )
    authority = active_resolver._authority
    store_test_receipts(authority, _identity_evidence(records))
    return active_resolver.resolve(
        records,
        evidence=authority,
        **kwargs,
    )


def _resolve_with_evidence(
    resolver: PaperIdentityResolver,
    records: list[dict[str, object]],
    evidence: list[dict[str, object]],
    **kwargs: object,
):
    authority = resolver._authority
    store_test_receipts(authority, evidence)
    return resolver.resolve(
        records,
        evidence=authority,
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
    resolver = PaperIdentityResolver(
        identity_authority=SQLitePaperIdentityAuthority(
            sqlite3.connect(":memory:"),
            signing_key=b"generated-evidence-test",
        )
    )
    result = _resolve_with_evidence(
        resolver,
        records,
        evidence,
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
    resolver = PaperIdentityResolver(
        identity_authority=SQLitePaperIdentityAuthority(
            sqlite3.connect(":memory:"),
            signing_key=b"deterministic-order-test",
        )
    )

    store_test_receipts(resolver._authority, evidence)
    forward = resolver.resolve(
        records,
        evidence=resolver._authority,
    )
    reverse = resolver.resolve(
        list(reversed(records)),
        evidence=resolver._authority,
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
    unresolved_resolver = PaperIdentityResolver(
        identity_authority=SQLitePaperIdentityAuthority(
            sqlite3.connect(":memory:"),
            signing_key=b"mixed-scope-unresolved",
        )
    )
    unresolved = _resolve_with_evidence(
        unresolved_resolver,
        records,
        evidence,
    )
    scoped_resolver = PaperIdentityResolver(
        identity_authority=SQLitePaperIdentityAuthority(
            sqlite3.connect(":memory:"),
            signing_key=b"mixed-scope-scoped",
        )
    )
    scoped = _resolve_with_evidence(
        scoped_resolver,
        records,
        evidence,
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

    resolver = PaperIdentityResolver(
        identity_authority=SQLitePaperIdentityAuthority(
            sqlite3.connect(":memory:"),
            signing_key=b"claim-binding-test",
        )
    )
    result = _resolve_with_evidence(resolver, records, evidence)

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


def test_incremental_enrichment_uses_persistent_authority_without_caller_state(
    tmp_path: Path,
) -> None:
    authority_path = tmp_path / "paper-identities.sqlite"
    signing_key = b"persistent-identity-authority"
    initial = [_record(record_id="arxiv", external_ids={"arxiv": "2401.01234v1"})]
    before = _resolve(
        initial,
        resolver=PaperIdentityResolver(
            identity_authority=SQLitePaperIdentityAuthority(
                authority_path,
                signing_key=signing_key,
            )
        ),
    ).canonical_papers[0]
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
        resolver=PaperIdentityResolver(
            identity_authority=SQLitePaperIdentityAuthority(
                authority_path,
                signing_key=signing_key,
            )
        ),
    )

    enriched_identity = after.canonical_papers[0]
    assert enriched_identity.paper_id != before.paper_id
    assert dict(enriched_identity.external_ids)["doi"] == "10.1/new-doi"
    assert after.identity_redirects == (
        (before.paper_id, enriched_identity.paper_id),
    )


def test_authenticated_bridge_creates_bound_redirect_without_caller_mapping(
    tmp_path: Path,
) -> None:
    authority_path = tmp_path / "paper-identities.sqlite"
    signing_key = b"redirect-authority"

    def resolver() -> PaperIdentityResolver:
        return PaperIdentityResolver(
            identity_authority=SQLitePaperIdentityAuthority(
                authority_path,
                signing_key=signing_key,
            )
        )

    arxiv = _resolve(
        [_record(record_id="arxiv", external_ids={"arxiv": "2401.01234"})],
        resolver=resolver(),
    ).canonical_papers[0]
    doi_record = _record(
        record_id="doi",
        title="Publisher Record Before Bridge",
        external_ids={"doi": "10.1/example"},
        evidence_ids=["ev-doi"],
    )
    doi = _resolve([doi_record], resolver=resolver()).canonical_papers[0]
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

    redirected = _resolve_with_evidence(resolver(), bridge, evidence)

    assert redirected.canonical_papers[0].paper_id == doi.paper_id
    assert redirected.identity_redirects == ((arxiv.paper_id, doi.paper_id),)
    receipt = redirected.identity_redirect_receipts[0]
    assert receipt.bridge_claim_sha256
    assert receipt.authority_signature_sha256


def test_identity_authority_rejects_tampered_persistent_receipt(
    tmp_path: Path,
) -> None:
    authority_path = tmp_path / "paper-identities.sqlite"
    authority = SQLitePaperIdentityAuthority(
        authority_path,
        signing_key=b"tamper-evident-authority",
    )
    _resolve(
        [_record()],
        resolver=PaperIdentityResolver(identity_authority=authority),
    )

    with sqlite3.connect(authority_path) as connection:
        connection.execute(
            """
            UPDATE paper_identity_authority
            SET payload_json = replace(
                payload_json,
                '2401.01234',
                '9999.99999'
            )
            """
        )

    with pytest.raises(IdentityAuthorityIntegrityError):
        _resolve(
            [_record()],
            resolver=PaperIdentityResolver(
                identity_authority=SQLitePaperIdentityAuthority(
                    authority_path,
                    signing_key=b"tamper-evident-authority",
                )
            ),
        )


def test_identity_authority_rejects_signed_but_misbound_redirect(
    tmp_path: Path,
) -> None:
    authority_path = tmp_path / "paper-identities.sqlite"
    signing_key = b"redirect-binding-authority"

    def resolver() -> PaperIdentityResolver:
        return PaperIdentityResolver(
            identity_authority=SQLitePaperIdentityAuthority(
                authority_path,
                signing_key=signing_key,
            )
        )

    _resolve(
        [_record(record_id="arxiv", external_ids={"arxiv": "2401.01234"})],
        resolver=resolver(),
    )
    _resolve(
        [
            _record(
                record_id="doi",
                title="Publisher Record Before Bridge",
                external_ids={"doi": "10.1/redirect-binding"},
                evidence_ids=["ev-doi"],
            )
        ],
        resolver=resolver(),
    )
    _resolve(
        [
            _record(
                record_id="bridge",
                external_ids={
                    "arxiv": "2401.01234",
                    "doi": "10.1/redirect-binding",
                },
                evidence_ids=["ev-bridge"],
            )
        ],
        resolver=resolver(),
    )

    with sqlite3.connect(authority_path) as connection:
        row = connection.execute(
            """
            SELECT dossier_id, privacy_scope, source_paper_id, payload_json
            FROM paper_identity_redirect_authority
            """
        ).fetchone()
        assert row is not None
        body = json.loads(row[3])
        body["source_authority_receipt_sha256"] = (
            body["target_authority_receipt_sha256"]
        )
        receipt_sha256 = content_sha256(body)
        signature_sha256 = hmac_sha256(
            signing_key,
            {
                "issuer_id": body["issuer_id"],
                "authority_receipt_sha256": receipt_sha256,
                "body": body,
            },
        )
        connection.execute(
            """
            UPDATE paper_identity_redirect_authority
            SET payload_json = ?, receipt_sha256 = ?, signature_sha256 = ?
            WHERE dossier_id = ? AND privacy_scope = ?
              AND source_paper_id = ?
            """,
            (
                canonical_json(body),
                receipt_sha256,
                signature_sha256,
                row[0],
                row[1],
                row[2],
            ),
        )

    with pytest.raises(
        IdentityAuthorityIntegrityError,
        match="not bound to authenticated identity history",
    ):
        _resolve(
            [
                _record(
                    record_id="arxiv-later",
                    external_ids={"arxiv": "2401.01234"},
                    evidence_ids=["ev-arxiv-later"],
                )
            ],
            resolver=resolver(),
        )


def test_identity_receipt_is_bound_to_exact_normalized_record_claim() -> None:
    original = _record()
    evidence = _identity_evidence([original])
    poisoned = dict(original)
    poisoned["title"] = "A Different Paper Reusing The Same Evidence"

    resolver = PaperIdentityResolver(
        identity_authority=SQLitePaperIdentityAuthority(
            sqlite3.connect(":memory:"),
            signing_key=b"exact-claim-binding",
        )
    )
    result = _resolve_with_evidence(
        resolver,
        [poisoned],
        evidence,
    )

    assert result.canonical_papers == ()
    assert "evidence_claim_mismatch:ev-a" in result.unresolved_records[0].reasons


def test_identity_receipt_without_claim_hash_cannot_establish_identity() -> None:
    record = _record()
    evidence = _identity_evidence([record])
    evidence[0].pop("claim_sha256")
    evidence[0]["claim_payload_sha256"] = ""
    evidence[0]["claim_sha256"] = ""

    resolver = PaperIdentityResolver(
        identity_authority=SQLitePaperIdentityAuthority(
            sqlite3.connect(":memory:"),
            signing_key=b"missing-claim-binding",
        )
    )
    result = _resolve_with_evidence(resolver, [record], evidence)

    assert result.canonical_papers == ()
    assert (
        "evidence_claim_hash_invalid:ev-a"
        in result.unresolved_records[0].reasons
    )


def test_reused_record_id_with_different_claim_cannot_hijack_identity(
    tmp_path: Path,
) -> None:
    authority_path = tmp_path / "paper-identities.sqlite"
    signing_key = b"record-claim-binding"

    def resolver() -> PaperIdentityResolver:
        return PaperIdentityResolver(
            identity_authority=SQLitePaperIdentityAuthority(
                authority_path,
                signing_key=signing_key,
            )
        )

    original = _record(record_id="provider-row", external_ids={})
    before = _resolve([original], resolver=resolver()).canonical_papers[0]
    forged = _record(
        record_id="provider-row",
        title="A Different Work Reusing A Provider Row ID",
        authors=["Mallory Example"],
        publication_date="2031-06-01",
        external_ids={},
        evidence_ids=["ev-forged-provider-row"],
    )

    after = _resolve([forged], resolver=resolver())

    assert len(after.canonical_papers) == 1
    assert after.canonical_papers[0].paper_id != before.paper_id
    assert after.identity_redirects == ()


def test_persistent_hard_id_collision_with_incompatible_authors_fails_closed(
    tmp_path: Path,
) -> None:
    authority_path = tmp_path / "paper-identities.sqlite"
    signing_key = b"persistent-collision-policy"

    def resolver() -> PaperIdentityResolver:
        return PaperIdentityResolver(
            identity_authority=SQLitePaperIdentityAuthority(
                authority_path,
                signing_key=signing_key,
            )
        )

    _resolve([_record()], resolver=resolver())
    poisoned = _record(
        record_id="poisoned-provider-row",
        title="Unrelated Work With A Reused arXiv Identifier",
        authors=["Mallory Example"],
        publication_date="2031-06-01",
        evidence_ids=["ev-poisoned"],
    )

    result = _resolve([poisoned], resolver=resolver())

    assert result.canonical_papers == ()
    assert (
        "identity_authority_conflict:incompatible_prior_identity_metadata"
        in result.unresolved_records[0].reasons
    )


def test_subset_plus_unrelated_authors_does_not_merge_on_shared_doi() -> None:
    records = [
        _record(
            record_id="short",
            authors=["Alice"],
            external_ids={"doi": "10.1/shared-authors"},
        ),
        _record(
            record_id="expanded",
            authors=["Alice", "Mallory", "Eve", "Trent"],
            external_ids={"doi": "10.1/shared-authors"},
            evidence_ids=["ev-expanded"],
        ),
    ]

    result = _resolve(records)

    assert result.canonical_papers == ()
    assert all(
        "incompatible_authorship" in item.reasons
        for item in result.unresolved_records
    )


def test_proper_author_subset_with_one_extra_fails_closed() -> None:
    records = [
        _record(
            record_id="short",
            authors=["Alice", "Bob", "Carol"],
            external_ids={"doi": "10.1/shared-authors"},
        ),
        _record(
            record_id="expanded",
            authors=["Alice", "Bob", "Carol", "Mallory"],
            external_ids={"doi": "10.1/shared-authors"},
            evidence_ids=["ev-expanded"],
        ),
    ]

    result = _resolve(records)

    assert result.canonical_papers == ()
    assert all(
        "incompatible_authorship" in item.reasons
        for item in result.unresolved_records
    )


def test_persisted_aliases_resolve_to_one_output_identity_when_input_is_split(
    tmp_path: Path,
) -> None:
    authority_path = tmp_path / "paper-identities.sqlite"
    signing_key = b"split-input-aggregation"

    def resolver() -> PaperIdentityResolver:
        return PaperIdentityResolver(
            identity_authority=SQLitePaperIdentityAuthority(
                authority_path,
                signing_key=signing_key,
            )
        )

    bridge = [
        _record(record_id="arxiv", external_ids={"arxiv": "2401.01234"}),
        _record(
            record_id="bridge",
            external_ids={
                "arxiv": "2401.01234",
                "doi": "10.1/split-input",
            },
            evidence_ids=["ev-bridge"],
        ),
    ]
    canonical_id = _resolve(bridge, resolver=resolver()).canonical_papers[0].paper_id
    split = [
        _record(
            record_id="arxiv-later",
            external_ids={"arxiv": "2401.01234"},
            evidence_ids=["ev-arxiv-later"],
        ),
        _record(
            record_id="doi-later",
            external_ids={"doi": "10.1/split-input"},
            evidence_ids=["ev-doi-later"],
        ),
    ]

    result = _resolve(split, resolver=resolver())

    assert len(result.canonical_papers) == 1
    assert result.canonical_papers[0].paper_id == canonical_id
    assert set(result.canonical_papers[0].source_record_ids) == {
        "arxiv",
        "bridge",
        "arxiv-later",
        "doi-later",
    }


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
        InMemoryEvidenceAuthority(
            [*evidence, dict(evidence[0])]
        )


def test_unknown_privacy_scope_fails_closed() -> None:
    records = [_record(privacy_scope="publci")]
    evidence = _identity_evidence(records)
    evidence[0]["privacy_scope"] = "public"

    resolver = PaperIdentityResolver(
        identity_authority=SQLitePaperIdentityAuthority(
            sqlite3.connect(":memory:"),
            signing_key=b"unknown-privacy-test",
        )
    )
    result = resolver.resolve(records, evidence=resolver._authority)

    assert result.canonical_papers == ()
    assert result.unresolved_records[0].reasons == (
        "invalid_source_record:ValueError",
    )
