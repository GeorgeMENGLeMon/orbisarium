from __future__ import annotations

from getinfo.sources.identity import canonicalize_url, reconcile_source_identity
from getinfo.sources.models import IdentityEvidence, SourceCandidate


def test_tracking_parameters_and_social_aliases_share_identity() -> None:
    assert canonicalize_url(
        "https://Twitter.com/Karpathy/?utm_source=newsletter#latest"
    ) == "https://x.com/karpathy"
    assert canonicalize_url("https://x.com/karpathy/") == "https://x.com/karpathy"


def test_identity_reconciliation_requires_independent_verified_evidence() -> None:
    candidate = SourceCandidate(
        id="source_person_blog",
        display_name="Researcher's Blog",
        source_type="personal_blog",
        canonical_url="https://person.example/blog/",
        identity_evidence=(
            IdentityEvidence(
                id="homepage_link",
                evidence_type="canonical_owner_page",
                source_url="https://person.example/",
                claim="Homepage links to the blog.",
                confidence=0.98,
                verified=True,
                independent=True,
            ),
            IdentityEvidence(
                id="university_profile",
                evidence_type="institutional_profile",
                source_url="https://university.example/people/researcher",
                claim="Institutional profile links to the same homepage.",
                confidence=0.95,
                verified=True,
                independent=True,
            ),
        ),
    )

    identity = reconcile_source_identity(candidate)

    assert identity.canonical_url == "https://person.example/blog"
    assert identity.verified is True
    assert identity.independent_evidence_count == 2
    assert len(identity.identity_key) == 64


def test_self_claimed_bio_does_not_verify_identity() -> None:
    candidate = SourceCandidate(
        id="source_social_only",
        display_name="Social Only",
        source_type="x_account",
        canonical_url="https://x.com/social_only",
        identity_evidence=(
            IdentityEvidence(
                id="bio",
                evidence_type="self_claimed_social_bio",
                source_url="https://x.com/social_only",
                claim="Self-described affiliation.",
                confidence=0.5,
                verified=False,
                independent=False,
            ),
        ),
    )

    identity = reconcile_source_identity(candidate)

    assert identity.verified is False
    assert identity.independent_evidence_count == 0


def test_duplicate_identity_claims_from_one_canonical_source_count_once() -> None:
    candidate = SourceCandidate(
        id="source_duplicate_identity_evidence",
        display_name="Researcher Blog",
        source_type="personal_blog",
        canonical_url="https://person.example/blog",
        identity_evidence=(
            IdentityEvidence(
                id="homepage_one",
                evidence_type="canonical_owner_page",
                source_url="https://person.example/?utm_source=a",
                claim="Homepage links the blog.",
                confidence=0.99,
                verified=True,
                independent=True,
            ),
            IdentityEvidence(
                id="homepage_two",
                evidence_type="institutional_profile",
                source_url="https://person.example/#profile",
                claim="The same homepage repeats the identity claim.",
                confidence=0.98,
                verified=True,
                independent=True,
            ),
        ),
    )

    identity = reconcile_source_identity(candidate)

    assert identity.independent_evidence_count == 1
    assert identity.verified is False


def test_institutional_source_can_verify_from_one_canonical_owner_record() -> None:
    candidate = SourceCandidate(
        id="source_university_lab",
        display_name="University AI Lab",
        source_type="university_lab_news",
        canonical_url="https://ai.example.edu/news",
        identity_evidence=(
            IdentityEvidence(
                id="institutional_profile",
                evidence_type="institutional_profile",
                source_url="https://www.example.edu/research/labs/ai",
                claim="The university directory links the lab news surface.",
                confidence=0.99,
                verified=True,
                independent=True,
            ),
        ),
    )

    identity = reconcile_source_identity(candidate)

    assert identity.verified is True
    assert identity.independent_evidence_count == 1
