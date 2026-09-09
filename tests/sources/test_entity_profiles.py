from __future__ import annotations

import sqlite3
from pathlib import Path

from getinfo.sources.models import ProfileChannel, ProfileClaim
from getinfo.sources.profiles import ProfilePolicy, ProfileService
from getinfo.storage.sqlite_capsule import init_sqlite


def _service(tmp_path: Path) -> tuple[sqlite3.Connection, ProfileService]:
    database = init_sqlite(tmp_path / "profiles.sqlite")
    connection = sqlite3.connect(database)
    service = ProfileService(connection, dialect="sqlite")
    service.register_entity(
        entity_id="person_yanli_chuan",
        entity_type="person",
        display_name="Yanli Chuan",
        canonical_url="https://person.example/",
        why_tracked="Frontier systems and machine learning research.",
    )
    for channel_type, url, status in (
        ("homepage", "https://person.example/", "verified"),
        ("google_scholar", "https://scholar.google.com/citations?user=abc", "verified"),
        ("linkedin", "https://linkedin.com/in/person", "probation"),
        ("x", "https://x.com/person", "probation"),
    ):
        service.add_channel(
            ProfileChannel(
                id=f"channel_{channel_type}",
                entity_id="person_yanli_chuan",
                channel_type=channel_type,
                url=url,
                handle=None,
                verification_status=status,
                evidence_ids=("identity_official",),
            )
        )
    return connection, service


def test_person_profile_merges_verified_multichannel_identity(tmp_path: Path) -> None:
    connection, service = _service(tmp_path)
    try:
        service.add_claim(
            ProfileClaim(
                id="claim_affiliation_verified",
                entity_id="person_yanli_chuan",
                claim_type="affiliation",
                claim_value="Example University AI Lab",
                valid_from="2025-01-01",
                valid_to=None,
                confidence=0.95,
                verification_status="verified",
                evidence_ids=("institutional_profile",),
            )
        )

        profile = service.build("person_yanli_chuan")

        assert profile.canonical_identity is True
        assert {"homepage", "google_scholar", "linkedin", "x"} <= set(
            profile.channel_types
        )
        assert profile.affiliation_timeline
        assert all(
            channel.verification_status in {"verified", "probation"}
            for channel in profile.channels
        )
        assert profile.current_affiliation == "Example University AI Lab"
    finally:
        connection.close()


def test_profile_keeps_conflicting_affiliation_as_unresolved(tmp_path: Path) -> None:
    connection, service = _service(tmp_path)
    try:
        service.add_claim(
            ProfileClaim(
                id="claim_affiliation_verified",
                entity_id="person_yanli_chuan",
                claim_type="affiliation",
                claim_value="Example University AI Lab",
                valid_from="2025-01-01",
                valid_to=None,
                confidence=0.95,
                verification_status="verified",
                evidence_ids=("institutional_profile",),
            )
        )
        service.add_claim(
            ProfileClaim(
                id="claim_affiliation_social",
                entity_id="person_yanli_chuan",
                claim_type="affiliation",
                claim_value="Unverified Startup",
                valid_from=None,
                valid_to=None,
                confidence=0.45,
                verification_status="unverified",
                evidence_ids=("social_bio",),
            )
        )

        profile = service.build("person_yanli_chuan")

        assert profile.current_affiliation == "Example University AI Lab"
        assert any(
            claim.claim_value == "Unverified Startup"
            for claim in profile.unresolved_claims
        )
        assert profile.current_affiliation_from_unverified_social_bio is False
    finally:
        connection.close()


def test_sparse_seed_refresh_preserves_enriched_profile_collections(
    tmp_path: Path,
) -> None:
    connection, service = _service(tmp_path)
    try:
        service.register_entity(
            entity_id="person_yanli_chuan",
            entity_type="person",
            display_name="Yanli Chuan",
            canonical_url="https://person.example/",
            why_tracked="Research profile enriched after initial seed.",
            papers=("paper_one",),
            projects=("project_one",),
            employment=("Example University",),
            raw={"enrichment": {"round": 2}},
            replace_existing_scalars=True,
        )
        service.register_entity(
            entity_id="person_yanli_chuan",
            entity_type="person",
            display_name="Yanli Chuan",
            canonical_url=None,
            why_tracked="Legacy tracked person awaiting profile expansion.",
            raw={"legacy_person": {"id": "person_yanli_chuan"}},
        )

        profile = service.build("person_yanli_chuan")

        assert profile.papers == ("paper_one",)
        assert profile.projects == ("project_one",)
        assert profile.employment == ("Example University",)
        assert profile.why_tracked == "Research profile enriched after initial seed."
    finally:
        connection.close()


def test_profile_policy_marks_required_sections_and_uses_claim_precedence(
    tmp_path: Path,
) -> None:
    database = init_sqlite(tmp_path / "profiles.sqlite")
    connection = sqlite3.connect(database)
    policy = ProfilePolicy(
        canonical_channel_types=frozenset({"homepage", "institutional_profile"}),
        public_channel_types=frozenset({"homepage"}),
        verified_claim_precedence=("institutional_profile", "social_bio"),
        required_person_sections=("papers", "projects"),
        required_lab_sections=("programs",),
        conflict_policy="keep_unresolved",
    )
    service = ProfileService(connection, dialect="sqlite", policy=policy)
    service.register_entity(
        entity_id="person_policy",
        entity_type="person",
        display_name="Policy Person",
        canonical_url="https://person.example/",
        why_tracked="Test precedence.",
    )
    service.add_claim(
        ProfileClaim(
            id="claim_social",
            entity_id="person_policy",
            claim_type="affiliation",
            claim_value="Social Startup",
            valid_from=None,
            valid_to=None,
            confidence=0.99,
            verification_status="verified",
            evidence_ids=("social_bio",),
        )
    )
    service.add_claim(
        ProfileClaim(
            id="claim_institutional",
            entity_id="person_policy",
            claim_type="affiliation",
            claim_value="Institutional Lab",
            valid_from=None,
            valid_to=None,
            confidence=0.8,
            verification_status="verified",
            evidence_ids=("institutional_profile",),
        )
    )

    profile = service.build("person_policy")

    assert profile.current_affiliation == "Institutional Lab"
    assert "required_section_missing:papers" in profile.unresolved_gaps
    assert "required_section_missing:projects" in profile.unresolved_gaps
    connection.close()


def test_public_profile_export_filters_non_public_channels(tmp_path: Path) -> None:
    database = init_sqlite(tmp_path / "profiles.sqlite")
    connection = sqlite3.connect(database)
    service = ProfileService(connection, dialect="sqlite")
    service.register_entity(
        entity_id="person_public_export",
        entity_type="person",
        display_name="Public Export",
        canonical_url="https://person.example/",
        why_tracked="Test public profile export.",
    )
    service.add_channel(
        ProfileChannel(
            id="channel_homepage",
            entity_id="person_public_export",
            channel_type="homepage",
            url="https://person.example/",
            handle=None,
            verification_status="verified",
            evidence_ids=("homepage",),
        )
    )
    service.add_channel(
        ProfileChannel(
            id="channel_private_notes",
            entity_id="person_public_export",
            channel_type="private_notes",
            url="getinfo://private/person-notes",
            handle=None,
            verification_status="verified",
            evidence_ids=("private_note",),
        )
    )

    exported = service.export_profile("person_public_export", public_only=True)

    assert [channel["channel_type"] for channel in exported["channels"]] == [
        "homepage"
    ]
    connection.close()


def test_profile_channel_id_collision_preserves_distinct_natural_channels(
    tmp_path: Path,
) -> None:
    database = init_sqlite(tmp_path / "profiles.sqlite")
    connection = sqlite3.connect(database)
    service = ProfileService(connection, dialect="sqlite")
    service.register_entity(
        entity_id="person_channel_collision",
        entity_type="person",
        display_name="Channel Collision",
        canonical_url=None,
        why_tracked="Exercise deterministic legacy channel id repair.",
    )

    for url in ("https://x.com/first-handle", "https://x.com/second-handle"):
        service.add_channel(
            ProfileChannel(
                id="profile_channel_person_channel_collision_x",
                entity_id="person_channel_collision",
                channel_type="x",
                url=url,
                handle=url.rsplit("/", 1)[-1],
                verification_status="probation",
                evidence_ids=("legacy_registry",),
            )
        )

    profile = service.build("person_channel_collision")

    assert {channel.url for channel in profile.channels} == {
        "https://x.com/first-handle",
        "https://x.com/second-handle",
    }
    assert len({channel.id for channel in profile.channels}) == 2
    connection.close()
