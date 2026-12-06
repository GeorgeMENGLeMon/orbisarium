from __future__ import annotations

import pytest

from getinfo.investigation.evidence_gain import (
    CanonicalSourceIdentity,
    EvidenceClaim,
    EvidenceContradiction,
    EvidenceSet,
    calculate_evidence_gain,
    canonical_source_identity,
    merge_evidence_sets,
)


def _source(
    *,
    url: str,
    family: str,
    evidence_id: str,
    provenance_kind: str,
    raw: dict[str, object] | None = None,
    verified: bool = True,
) -> CanonicalSourceIdentity:
    metadata = dict(raw or {})
    if verified:
        metadata["identity_verification"] = {
            "authority": "operator_verified",
            "verified": True,
            "independence_group": metadata.get("independence_group"),
            "source_family": family,
            "source_family_verified": True,
        }
    return canonical_source_identity(
        {
            "url": url,
            "source_type": family,
            "provider": provenance_kind,
            "raw": metadata,
            "evidence_id": evidence_id,
        }
    )


def test_official_rss_mirror_and_repost_collapse_to_one_independence_group() -> None:
    origin = "https://lab.example.org/research/world-models"
    sources = (
        _source(
            url=origin,
            family="official_research_blog",
            evidence_id="ev_official",
            provenance_kind="official",
        ),
        _source(
            url="https://lab.example.org/feed/world-models.xml",
            family="rss",
            evidence_id="ev_rss",
            provenance_kind="rss",
            raw={"origin_url": origin},
        ),
        _source(
            url="https://reader.example.net/world-models",
            family="mirror",
            evidence_id="ev_mirror",
            provenance_kind="mirror",
            raw={"canonical_url": origin},
        ),
        _source(
            url="https://x.com/researcher/status/123",
            family="social_post",
            evidence_id="ev_repost",
            provenance_kind="repost",
            raw={"origin_url": origin},
        ),
    )

    evidence = EvidenceSet(
        sources=sources,
        claims=(),
        contradictions=(),
        critical_gaps=(),
        blackboard_anchor="bb_1",
        context_anchor="ctx_1",
    )

    assert evidence.independent_source_count == 1
    assert len({source.independence_group for source in sources}) == 1


def test_paper_code_and_official_lab_explanation_count_as_three_independent_sources() -> None:
    paper = _source(
        url="https://arxiv.org/abs/2606.12345",
        family="paper",
        evidence_id="ev_paper",
        provenance_kind="arxiv_api",
        raw={"arxiv_id": "2606.12345"},
    )
    openalex_alias = _source(
        url="https://openalex.org/W123",
        family="paper_index",
        evidence_id="ev_openalex",
        provenance_kind="openalex",
        raw={"arxiv_id": "2606.12345"},
    )
    code = _source(
        url="https://github.com/lab/world-model-code",
        family="code_repository",
        evidence_id="ev_code",
        provenance_kind="github",
        raw={"upstream_full_name": "lab/world-model-code"},
    )
    lab = _source(
        url="https://lab.example.org/blog/world-model-method",
        family="official_research_blog",
        evidence_id="ev_lab",
        provenance_kind="official",
    )

    evidence = EvidenceSet(
        sources=(paper, openalex_alias, code, lab),
        claims=(),
        contradictions=(),
        critical_gaps=(),
        blackboard_anchor="bb_2",
        context_anchor="ctx_2",
    )

    assert paper.independence_group == openalex_alias.independence_group
    assert evidence.independent_source_count == 3
    assert evidence.verified_source_family_count == 3


def test_verified_first_party_provider_api_can_establish_repository_identity() -> None:
    source = canonical_source_identity(
        {
            "url": "https://github.com/mit-han-lab/kernel-design-agents",
            "source_type": "github_repo",
            "provider": "github_repos",
            "raw": {
                "full_name": "mit-han-lab/kernel-design-agents",
                "identity_verification": {
                    "authority": "provider_api_verified",
                    "verified": True,
                    "independence_group": "repo:github:mit-han-lab/kernel-design-agents",
                    "source_family": "github_repo",
                    "source_family_verified": True,
                },
            },
            "evidence_id": "ev_github_api",
        }
    )

    assert source.independence_verified is True
    assert source.source_family_verified is True
    assert source.counts_as_independent is True


def test_exact_arxiv_fulltext_can_establish_verified_paper_identity() -> None:
    source = canonical_source_identity(
        {
            "url": "https://arxiv.org/html/2601.00227v1",
            "source_type": "paper_fulltext",
            "provider": "direct_source_fetch",
            "raw": {
                "arxiv_id": "2601.00227v1",
                "identity_verification": {
                    "authority": "provider_exact_fulltext",
                    "verified": True,
                    "independence_group": "paper:arxiv:2601.00227",
                    "source_family": "paper_fulltext",
                    "source_family_verified": True,
                },
            },
            "evidence_id": "ev_arxiv_fulltext",
        }
    )

    assert source.independence_verified is True
    assert source.source_family_verified is True
    assert source.counts_as_independent is True


def test_exact_fulltext_authority_does_not_verify_an_arbitrary_web_document() -> None:
    source = canonical_source_identity(
        {
            "url": "https://example.org/paper-like-page",
            "source_type": "paper_fulltext",
            "provider": "direct_source_fetch",
            "raw": {
                "arxiv_id": "2601.00227v1",
                "identity_verification": {
                    "authority": "provider_exact_fulltext",
                    "verified": True,
                    "independence_group": "paper:arxiv:2601.00227",
                    "source_family": "paper_fulltext",
                    "source_family_verified": True,
                },
            },
            "evidence_id": "ev_untrusted_fulltext",
        }
    )

    assert source.independence_verified is False
    assert source.source_family_verified is False
    assert source.counts_as_independent is False


def test_distinct_urls_without_verified_identity_metadata_are_not_independent() -> None:
    evidence = EvidenceSet(
        sources=(
            _source(
                url="https://one.example.org/a",
                family="official_blog",
                evidence_id="ev_one",
                provenance_kind="web_search",
                verified=False,
            ),
            _source(
                url="https://two.example.net/b",
                family="paper_index",
                evidence_id="ev_two",
                provenance_kind="web_search",
                verified=False,
            ),
            _source(
                url="https://three.example.com/c",
                family="code_repository",
                evidence_id="ev_three",
                provenance_kind="web_search",
                verified=False,
            ),
        ),
        claims=(),
        contradictions=(),
        critical_gaps=(),
        blackboard_anchor="bb_unverified",
        context_anchor="ctx_unverified",
    )

    assert evidence.independent_source_count == 0
    assert evidence.verified_source_family_count == 0
    assert all(not source.counts_as_independent for source in evidence.sources)


@pytest.mark.parametrize(
    "provenance_kind",
    (
        "task_seed",
        "publication_seed",
        "source_record_seed",
        "deterministic_fallback",
        "generated_synthesis",
        "query_stub",
    ),
)
def test_seed_fallback_generated_and_query_stub_never_count_as_independent(
    provenance_kind: str,
) -> None:
    source = _source(
        url=f"https://example.org/{provenance_kind}",
        family="official_blog",
        evidence_id=f"ev_{provenance_kind}",
        provenance_kind=provenance_kind,
        verified=True,
    )

    assert source.independence_verified is True
    assert source.counts_as_independent is False


def test_distinct_groups_from_one_verified_family_do_not_satisfy_family_diversity() -> None:
    sources = tuple(
        _source(
            url=f"https://papers.example.org/{index}",
            family="paper_index",
            evidence_id=f"ev_paper_{index}",
            provenance_kind="paper_api",
            raw={"independence_group": f"paper:{index}"},
        )
        for index in range(3)
    )
    evidence = EvidenceSet(
        sources=sources,
        claims=(),
        contradictions=(),
        critical_gaps=(),
        blackboard_anchor="bb_family",
        context_anchor="ctx_family",
    )

    assert evidence.independent_source_count == 3
    assert evidence.verified_source_family_count == 1


def test_repeated_aliases_queries_and_claims_produce_zero_gain() -> None:
    source = _source(
        url="https://example.org/paper",
        family="paper",
        evidence_id="ev_1",
        provenance_kind="official",
    )
    claim = EvidenceClaim(
        claim_id="claim_1",
        normalized_proposition="The method improves the declared benchmark.",
        claim_type="fact",
        supporting_evidence_ids=("ev_1",),
        contradicting_evidence_ids=(),
        confidence=0.82,
        unresolved_gaps=(),
    )
    previous = EvidenceSet(
        sources=(source,),
        claims=(claim,),
        contradictions=(),
        critical_gaps=("missing_independent_replication",),
        blackboard_anchor="bb_previous",
        context_anchor="ctx_previous",
    )
    repeated = canonical_source_identity(
        {
            "url": "https://example.org/paper?utm_source=rss",
            "source_type": "rss",
            "provider": "rss",
            "raw": {"origin_url": "https://example.org/paper"},
            "evidence_id": "ev_1",
        }
    )
    current = merge_evidence_sets(
        previous,
        EvidenceSet(
            sources=(repeated,),
            claims=(claim,),
            contradictions=(),
            critical_gaps=("missing_independent_replication",),
            blackboard_anchor="bb_current",
            context_anchor="ctx_current",
        ),
    )

    gain = calculate_evidence_gain(previous, current)

    assert gain.scalar == 0
    assert gain.has_progress is False
    assert gain.new_independent_source_groups == ()
    assert gain.new_supported_claim_ids == ()
    assert gain.resolved_critical_gaps == ()
    assert gain.duplicate_or_repeated_evidence_count >= 1


def test_critic_cannot_resolve_a_gap_without_new_grounded_evidence() -> None:
    source = _source(
        url="https://example.org/seed",
        family="paper",
        evidence_id="ev_seed",
        provenance_kind="official",
    )
    previous = EvidenceSet(
        sources=(source,),
        claims=(),
        contradictions=(),
        critical_gaps=("missing_independent_replication",),
        blackboard_anchor="bb_before",
        context_anchor="ctx_before",
    )
    critic_only_update = EvidenceSet(
        sources=(source,),
        claims=(),
        contradictions=(),
        critical_gaps=(),
        blackboard_anchor="bb_after",
        context_anchor="ctx_after",
    )

    gain = calculate_evidence_gain(previous, critic_only_update)

    assert gain.resolved_critical_gaps == ()
    assert gain.scalar == 0


def test_new_contradiction_is_gain_but_remains_an_open_completion_blocker() -> None:
    source = _source(
        url="https://example.org/paper",
        family="paper",
        evidence_id="ev_support",
        provenance_kind="official",
    )
    counter = _source(
        url="https://independent.example.net/replication",
        family="independent_replication",
        evidence_id="ev_counter",
        provenance_kind="paper",
    )
    previous = EvidenceSet(
        sources=(source,),
        claims=(),
        contradictions=(),
        critical_gaps=(),
        blackboard_anchor="bb_previous",
        context_anchor="ctx_previous",
    )
    contradiction = EvidenceContradiction(
        contradiction_id="contradiction_1",
        proposition="The reported gain disappears under the independent baseline.",
        severity="high",
        evidence_ids=("ev_support", "ev_counter"),
        resolved=False,
    )
    current = merge_evidence_sets(
        previous,
        EvidenceSet(
            sources=(source, counter),
            claims=(),
            contradictions=(contradiction,),
            critical_gaps=(),
            blackboard_anchor="bb_current",
            context_anchor="ctx_current",
        ),
    )

    gain = calculate_evidence_gain(previous, current)

    assert gain.new_contradiction_ids == ("contradiction_1",)
    assert gain.has_progress is True
    assert current.has_unresolved_high_contradiction is True


def test_claims_cannot_reference_evidence_outside_the_grounded_source_set() -> None:
    source = _source(
        url="https://example.org/source",
        family="official",
        evidence_id="ev_known",
        provenance_kind="official",
    )
    claim = EvidenceClaim(
        claim_id="claim_unknown",
        normalized_proposition="An ungrounded statement.",
        claim_type="fact",
        supporting_evidence_ids=("ev_missing",),
        contradicting_evidence_ids=(),
        confidence=0.9,
        unresolved_gaps=(),
    )

    with pytest.raises(ValueError, match="ungrounded evidence"):
        EvidenceSet(
            sources=(source,),
            claims=(claim,),
            contradictions=(),
            critical_gaps=(),
            blackboard_anchor="bb",
            context_anchor="ctx",
        )
