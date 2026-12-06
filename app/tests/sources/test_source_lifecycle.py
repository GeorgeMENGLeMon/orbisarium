from __future__ import annotations

import sqlite3
from dataclasses import replace
from pathlib import Path

import pytest

from getinfo.sources.capture_policy import CapturePolicy
from getinfo.sources.models import (
    CaptureReceipt,
    IdentityEvidence,
    SourceCandidate,
)
from getinfo.sources.quality import QualityPolicy, evaluate_source_candidate
from getinfo.sources.registry import SourceUniverseService
from getinfo.storage.sqlite_capsule import init_sqlite


def _successful_capture(index: int) -> CaptureReceipt:
    return CaptureReceipt(
        id=f"capture_{index}",
        success=True,
        captured_at=f"2026-07-10T0{index}:00:00+00:00",
        method="rss",
        content_sha256=f"{index:064x}",
        body_bytes=4096,
        status_code=200,
        error_type=None,
        privacy_scope="public",
    )


def test_verified_official_feed_can_enter_high_trust_after_capture_check() -> None:
    candidate = SourceCandidate(
        id="source_example_lab",
        display_name="Example Lab Research",
        source_type="official_research_blog",
        canonical_url="https://example.edu/lab/blog",
        identity_evidence=(
            IdentityEvidence(
                id="identity_lab_page",
                evidence_type="canonical_owner_page",
                source_url="https://example.edu/lab/",
                claim="The lab links to this research blog.",
                confidence=0.99,
                verified=True,
                independent=True,
            ),
        ),
        capture_receipts=tuple(_successful_capture(index) for index in range(1, 4)),
    )

    decision = evaluate_source_candidate(candidate, QualityPolicy.defaults())

    assert decision.target_status == "high_trust_active"
    assert decision.blockers == ()
    assert decision.quality.identity_confidence >= 0.9
    assert decision.quality.authority >= 0.85


def test_duplicate_or_internally_invalid_capture_receipts_cannot_promote() -> None:
    valid = _successful_capture(1)
    invalid = CaptureReceipt(
        id="capture_2",
        success=True,
        captured_at="2026-07-10T02:00:00+00:00",
        method="rss",
        content_sha256=None,
        body_bytes=0,
        status_code=503,
        error_type="upstream_unavailable",
        privacy_scope="public",
    )
    candidate = SourceCandidate(
        id="source_duplicate_receipts",
        display_name="Duplicate Receipt Lab",
        source_type="official_research_blog",
        canonical_url="https://duplicate.example/research",
        identity_evidence=(
            IdentityEvidence(
                id="official_identity",
                evidence_type="canonical_owner_page",
                source_url="https://duplicate.example/",
                claim="Canonical site owns the research feed.",
                confidence=0.99,
                verified=True,
                independent=True,
            ),
        ),
        capture_receipts=(valid, valid, invalid),
    )

    decision = evaluate_source_candidate(candidate, QualityPolicy.defaults())

    assert decision.target_status == "canonical_verified"
    assert "capture_history_not_yet_sufficient" in decision.blockers
    assert decision.quality.capture_health == 0.5


def test_primary_finance_source_needs_repeated_verified_capture() -> None:
    candidate = SourceCandidate(
        id="source_verified_ir",
        display_name="Company Investor Relations",
        source_type="investor_relations",
        canonical_url="https://company.example/investors",
        identity_evidence=(
            IdentityEvidence(
                id="official_registry",
                evidence_type="official_registry",
                source_url="https://exchange.example/company",
                claim="The exchange registry links this investor-relations page.",
                confidence=0.99,
                verified=True,
                independent=True,
            ),
            IdentityEvidence(
                id="canonical_owner",
                evidence_type="canonical_owner_page",
                source_url="https://company.example/",
                claim="The company canonical domain owns this investor-relations page.",
                confidence=0.99,
                verified=True,
                independent=True,
            ),
        ),
    )

    decision = evaluate_source_candidate(candidate, QualityPolicy.defaults())

    assert decision.target_status == "canonical_verified"
    assert "capture_history_not_yet_sufficient" in decision.blockers


def test_social_candidate_needs_cross_source_identity_evidence() -> None:
    candidate = SourceCandidate(
        id="source_unverified_x",
        display_name="Unverified Research Account",
        source_type="x_account",
        canonical_url="https://x.com/example",
        identity_evidence=(
            IdentityEvidence(
                id="self_bio",
                evidence_type="self_claimed_social_bio",
                source_url="https://x.com/example",
                claim="Claims to be a researcher.",
                confidence=0.45,
                verified=False,
                independent=False,
            ),
        ),
        popularity={"followers": 1_000_000, "likes": 20_000_000},
    )

    decision = evaluate_source_candidate(candidate, QualityPolicy.defaults())

    assert decision.target_status == "probation"
    assert "insufficient_identity_evidence" in decision.blockers
    assert decision.quality.authority < 0.6


def test_verified_finance_specialist_requires_transparent_track_record() -> None:
    candidate = SourceCandidate(
        id="source_finance_specialist",
        display_name="AI Infrastructure Analyst",
        source_type="financial_specialist",
        canonical_url="https://analysis.example.com/ai-infrastructure",
        identity_evidence=(
            IdentityEvidence(
                id="verified_employer_profile",
                evidence_type="verified_employer_profile",
                source_url="https://firm.example.com/team/analyst",
                claim="Employer profile verifies identity and role.",
                confidence=0.96,
                verified=True,
                independent=True,
            ),
            IdentityEvidence(
                id="filing_citation_history",
                evidence_type="primary_source_citation_history",
                source_url="https://analysis.example.com/archive",
                claim="Archive cites filings and records dated forecasts.",
                confidence=0.9,
                verified=True,
                independent=True,
            ),
            IdentityEvidence(
                id="historical_accuracy_record",
                evidence_type="historical_accuracy_record",
                source_url="https://analysis.example.com/dated-forecast-scorecard",
                claim="Dated forecasts are scored against later primary evidence.",
                confidence=0.88,
                verified=True,
                independent=True,
            ),
            IdentityEvidence(
                id="reasoning_transparency",
                evidence_type="reasoning_transparency",
                source_url="https://analysis.example.com/methodology",
                claim="The analyst publishes assumptions and valuation methodology.",
                confidence=0.9,
                verified=True,
                independent=True,
            ),
        ),
        capture_receipts=tuple(_successful_capture(index) for index in range(1, 4)),
        quality_overrides={
            "information_density": 0.88,
            "historical_value": 0.84,
            "originality": 0.82,
            "noise_risk": 0.12,
            "manipulation_risk": 0.08,
        },
    )

    decision = evaluate_source_candidate(candidate, QualityPolicy.defaults())

    assert decision.target_status == "specialist_active"
    assert decision.trust_ceiling == "specialist"


def test_anonymous_price_chatter_is_quarantined_even_when_popular() -> None:
    candidate = SourceCandidate(
        id="source_anonymous_price_chatter",
        display_name="Anonymous AI Coin Calls",
        source_type="anonymous_price_chatter",
        canonical_url="https://social.example/anonymous-calls",
        popularity={"followers": 2_000_000, "likes": 40_000_000},
    )

    decision = evaluate_source_candidate(candidate, QualityPolicy.defaults())

    assert decision.target_status == "quarantined"
    assert "high_manipulation_or_noise_risk" in decision.blockers


def test_capture_policy_is_adaptive_by_source_role_and_health() -> None:
    policy = CapturePolicy.defaults()

    official = policy.schedule(
        source_type="official_research_blog",
        priority="p0",
        capture_health=0.98,
        changed_recently=True,
    )
    unstable_social = policy.schedule(
        source_type="x_account",
        priority="p1",
        capture_health=0.2,
        changed_recently=False,
    )

    assert official.interval_minutes <= 60
    assert unstable_social.interval_minutes >= 24 * 60
    assert unstable_social.requires_manual_review is True


def test_quality_and_capture_policy_load_from_repo_config() -> None:
    repo = Path(__file__).resolve().parents[2]

    quality = QualityPolicy.from_path(repo / "config" / "source-quality-policy.yaml")
    capture = CapturePolicy.from_path(repo / "config" / "capture-policy.yaml")

    assert quality.high_trust_capture_successes == 3
    assert quality.specialist_information_density == 0.75
    assert quality.quarantine_manipulation_risk == 0.8
    assert capture.base_intervals["official_research_blog"] == 60
    assert capture.manual_review_below == 0.35
    assert capture.stale_after_intervals == 2
    assert capture.profile_refresh_minutes["active_people_labs"] == 1440
    assert capture.private_runtime == "local_hybrid_only"
    assert capture.auto_captcha is False
    assert capture.credential_export is False
    assert capture.profile_refresh_interval("graph_expansion") == 10080
    assert capture.allows_runtime(
        privacy_scope="private_personalized",
        runtime_profile="vps_public",
    ) is False
    assert capture.allows_runtime(
        privacy_scope="private_personalized",
        runtime_profile="local_hybrid",
    ) is True
    assert quality.high_trust_identity_confidence == 0.9
    assert quality.policy_version == "source-quality-v2"
    assert {
        "primary_source_citation_history",
        "historical_accuracy_record",
        "reasoning_transparency",
    } <= quality.specialist_required_evidence_types


def test_admit_persists_identity_quality_capture_and_refresh_policy(
    tmp_path: Path,
) -> None:
    database = init_sqlite(tmp_path / "sources.sqlite")
    connection = sqlite3.connect(database)
    service = SourceUniverseService(
        connection,
        dialect="sqlite",
        object_root=tmp_path / "objects",
    )
    candidate = SourceCandidate(
        id="source_persisted_lab",
        display_name="Persisted Lab",
        source_type="official_research_blog",
        canonical_url="https://lab.example/research/",
        identity_evidence=(
            IdentityEvidence(
                id="official_link",
                evidence_type="canonical_owner_page",
                source_url="https://lab.example/",
                claim="Official lab page links to research.",
                confidence=0.99,
                verified=True,
                independent=True,
            ),
        ),
        capture_receipts=tuple(_successful_capture(index) for index in range(1, 4)),
        raw={"priority": "p0", "language": "en", "geography": "global"},
    )

    admitted = service.admit(candidate)
    stored = service.registry.get(candidate.id)

    assert admitted.lifecycle_status == "high_trust_active"
    assert stored == admitted
    assert service.registry.count_identity_evidence(candidate.id) == 1
    assert service.registry.count_capture_receipts(candidate.id) == 3
    assert service.registry.latest_quality_assessment(candidate.id) is not None
    assert admitted.raw["refresh_policy"]["interval_minutes"] <= 60
    connection.close()


def test_quality_assessment_persists_configured_policy_version(
    tmp_path: Path,
) -> None:
    database = init_sqlite(tmp_path / "sources.sqlite")
    connection = sqlite3.connect(database)
    service = SourceUniverseService(
        connection,
        dialect="sqlite",
        object_root=tmp_path / "objects",
        quality_policy=replace(
            QualityPolicy.defaults(),
            policy_version="source-quality-experiment-v9",
        ),
    )
    service.admit(
        SourceCandidate(
            id="source_policy_version",
            display_name="Policy Version Source",
            source_type="personal_blog",
            canonical_url="https://policy-version.example/blog",
        )
    )

    assessment = service.registry.latest_quality_assessment(
        "source_policy_version"
    )

    assert assessment is not None
    assert assessment["policy_version"] == "source-quality-experiment-v9"
    connection.close()


def test_admit_rejects_conflicting_receipts_with_the_same_id(tmp_path: Path) -> None:
    database = init_sqlite(tmp_path / "sources.sqlite")
    connection = sqlite3.connect(database)
    service = SourceUniverseService(
        connection,
        dialect="sqlite",
        object_root=tmp_path / "objects",
    )
    first = _successful_capture(1)
    conflict = CaptureReceipt(
        id=first.id,
        success=False,
        captured_at=first.captured_at,
        method=first.method,
        content_sha256=None,
        body_bytes=0,
        status_code=503,
        error_type="upstream_unavailable",
        privacy_scope="public",
    )
    candidate = SourceCandidate(
        id="source_conflicting_receipts",
        display_name="Conflicting Receipts",
        source_type="official_research_blog",
        canonical_url="https://conflict.example/research",
        capture_receipts=(first, conflict),
    )

    with pytest.raises(ValueError, match="conflicting capture receipt"):
        service.admit(candidate)

    assert service.registry.get_optional(candidate.id) is None
    connection.close()


def test_specialist_quality_overrides_cannot_replace_required_evidence() -> None:
    candidate = SourceCandidate(
        id="source_unsupported_specialist",
        display_name="Unsupported Specialist",
        source_type="financial_specialist",
        canonical_url="https://unsupported.example/analysis",
        identity_evidence=(
            IdentityEvidence(
                id="canonical_owner",
                evidence_type="canonical_owner_page",
                source_url="https://unsupported.example/",
                claim="The author owns the analysis site.",
                confidence=0.99,
                verified=True,
                independent=True,
            ),
            IdentityEvidence(
                id="verified_employer",
                evidence_type="verified_employer_profile",
                source_url="https://firm.example/analyst",
                claim="Employer verifies the author identity.",
                confidence=0.99,
                verified=True,
                independent=True,
            ),
        ),
        capture_receipts=tuple(_successful_capture(index) for index in range(1, 4)),
        quality_overrides={
            "information_density": 1.0,
            "historical_value": 1.0,
            "noise_risk": 0.0,
            "manipulation_risk": 0.0,
        },
    )

    decision = evaluate_source_candidate(candidate, QualityPolicy.defaults())

    assert decision.target_status == "probation"
    assert "specialist_evidence_not_sufficient" in decision.blockers


def test_failed_refresh_degrades_source_without_erasing_prior_receipts(
    tmp_path: Path,
) -> None:
    database = init_sqlite(tmp_path / "sources.sqlite")
    connection = sqlite3.connect(database)
    service = SourceUniverseService(
        connection,
        dialect="sqlite",
        object_root=tmp_path / "objects",
    )
    candidate = SourceCandidate(
        id="source_refresh_lab",
        display_name="Refresh Lab",
        source_type="official_research_blog",
        canonical_url="https://refresh.example/research",
        identity_evidence=(
            IdentityEvidence(
                id="official_link",
                evidence_type="canonical_owner_page",
                source_url="https://refresh.example/",
                claim="Official ownership.",
                confidence=0.99,
                verified=True,
                independent=True,
            ),
        ),
        capture_receipts=tuple(_successful_capture(index) for index in range(1, 4)),
    )
    service.admit(candidate)
    failure = CaptureReceipt(
        id="capture_failure",
        success=False,
        captured_at="2026-07-11T00:00:00+00:00",
        method="rss",
        content_sha256=None,
        body_bytes=0,
        status_code=503,
        error_type="upstream_unavailable",
        privacy_scope="public",
    )

    refreshed = service.refresh(candidate.id, failure)

    assert refreshed.lifecycle_status == "canonical_verified"
    assert service.registry.count_capture_receipts(candidate.id) == 4
    assert refreshed.quality.capture_health == 0.75
    connection.close()


def test_refresh_cannot_replace_immutable_capture_receipt(tmp_path: Path) -> None:
    database = init_sqlite(tmp_path / "sources.sqlite")
    connection = sqlite3.connect(database)
    service = SourceUniverseService(
        connection,
        dialect="sqlite",
        object_root=tmp_path / "objects",
    )
    candidate = SourceCandidate(
        id="source_immutable_receipts",
        display_name="Immutable Receipt Lab",
        source_type="official_research_blog",
        canonical_url="https://immutable.example/research",
        identity_evidence=(
            IdentityEvidence(
                id="immutable_identity",
                evidence_type="canonical_owner_page",
                source_url="https://immutable.example/",
                claim="Canonical ownership.",
                confidence=0.99,
                verified=True,
                independent=True,
            ),
        ),
        capture_receipts=tuple(_successful_capture(index) for index in range(1, 4)),
    )
    service.admit(candidate)
    replacement = CaptureReceipt(
        id="capture_1",
        success=False,
        captured_at="2026-07-11T00:00:00+00:00",
        method="rss",
        content_sha256=None,
        body_bytes=0,
        status_code=503,
        error_type="upstream_unavailable",
        privacy_scope="public",
    )

    with pytest.raises(ValueError, match="immutable capture receipt"):
        service.refresh(candidate.id, replacement)

    stored = service.registry.get(candidate.id)
    assert stored.lifecycle_status == "high_trust_active"
    assert service.registry.count_capture_receipts(candidate.id) == 3
    connection.close()


def test_refreshing_identity_alias_uses_canonical_evidence_and_receipts(
    tmp_path: Path,
) -> None:
    database = init_sqlite(tmp_path / "sources.sqlite")
    connection = sqlite3.connect(database)
    service = SourceUniverseService(
        connection,
        dialect="sqlite",
        object_root=tmp_path / "objects",
    )
    canonical = SourceCandidate(
        id="source_canonical_lab",
        display_name="Canonical Lab",
        source_type="official_research_blog",
        canonical_url="https://alias.example/research",
        identity_evidence=(
            IdentityEvidence(
                id="alias_identity",
                evidence_type="canonical_owner_page",
                source_url="https://alias.example/",
                claim="Canonical ownership.",
                confidence=0.99,
                verified=True,
                independent=True,
            ),
        ),
        capture_receipts=tuple(_successful_capture(index) for index in range(1, 4)),
    )
    service.admit(canonical)
    service.admit(
        SourceCandidate(
            id="source_alias_lab",
            display_name="Alias Lab",
            source_type="official_research_blog",
            canonical_url="https://alias.example/research?utm_source=registry",
        )
    )
    failure = CaptureReceipt(
        id="capture_4",
        success=False,
        captured_at="2026-07-11T00:00:00+00:00",
        method="rss",
        content_sha256=None,
        body_bytes=0,
        status_code=503,
        error_type="upstream_unavailable",
        privacy_scope="public",
    )

    refreshed = service.refresh("source_alias_lab", failure)

    assert refreshed.id == "source_canonical_lab"
    assert refreshed.lifecycle_status == "canonical_verified"
    assert service.registry.count_identity_evidence(refreshed.id) == 1
    assert service.registry.count_capture_receipts(refreshed.id) == 4
    connection.close()


def test_private_capture_refresh_is_blocked_on_public_vps_runtime(
    tmp_path: Path,
) -> None:
    database = init_sqlite(tmp_path / "sources.sqlite")
    connection = sqlite3.connect(database)
    service = SourceUniverseService(
        connection,
        dialect="sqlite",
        object_root=tmp_path / "objects",
    )
    source = service.admit(
        SourceCandidate(
            id="source_private_feed",
            display_name="Private Feed",
            source_type="personal_collection",
            canonical_url="getinfo://private/feed",
            privacy_scope="private_personalized",
        )
    )
    receipt = CaptureReceipt(
        id="private_capture_1",
        success=True,
        captured_at="2026-07-11T00:00:00+00:00",
        method="browser_profile",
        content_sha256="1" * 64,
        body_bytes=4096,
        status_code=200,
        error_type=None,
        privacy_scope="private_personalized",
    )

    with pytest.raises(PermissionError, match="runtime policy"):
        service.refresh(source.id, receipt, runtime_profile="vps_public")

    assert service.registry.count_capture_receipts(source.id) == 0
    connection.close()
