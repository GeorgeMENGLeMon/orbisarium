from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from getinfo.collectors.target_radar_x_bridge import (
    build_public_following_candidate_manifest,
    build_public_x_verification_manifest,
    evaluate_x_profile_readiness,
    fetch_public_following_seed,
    project_public_following_seed,
    tracked_x_handle_map,
)
from getinfo.intelligence.target_radar import sync_target_radar_registry
from getinfo.storage.sqlite_capsule import init_sqlite


def _healthy_payload() -> dict:
    return {
        "platform": "x",
        "capture_mode": "persistent_profile_headless",
        "captured_at": "2026-08-31T02:00:00Z",
        "profile": {"handle": "researcher", "url": "https://x.com/researcher"},
        "following": {
            "status": "pass",
            "diagnostics": {
                "actual_url": "https://x.com/researcher/following",
                "page_text_length": 2400,
                "needs_login": False,
                "captcha_likely": False,
            },
            "accounts": [{"handle": "karpathy", "bio": "private context"}],
        },
        "home_feed": {
            "status": "pass",
            "diagnostics": {
                "actual_url": "https://x.com/home",
                "page_text_length": 4100,
                "needs_login": False,
                "captcha_likely": False,
            },
            "items": [
                {
                    "url": "https://x.com/karpathy/status/2083749667410727319?s=20",
                    "body_text": "private personalized body must never leave this machine",
                    "comments": ["private reply"],
                    "privacy_level": "personalized_timeline",
                },
                {
                    "url": "https://twitter.com/drfeifei/status/2082137344547963269",
                    "body_text": "another private feed body",
                },
                {"url": "https://x.com/home", "body_text": "not a public status"},
            ],
        },
        "bookmarks": {
            "status": "pass",
            "diagnostics": {"page_text_length": 1200},
            "items": [
                {
                    "url": "https://x.com/karpathy/status/2083749667410727319",
                    "body_text": "duplicate private bookmark body",
                }
            ],
        },
    }


def test_x_profile_readiness_requires_profile_home_and_following(tmp_path: Path) -> None:
    profile_dir = tmp_path / "x-profile"
    profile_dir.mkdir()

    result = evaluate_x_profile_readiness(_healthy_payload(), profile_dir=profile_dir)

    assert result["status"] == "pass"
    assert result["ready"] is True
    assert result["profileHandle"] == "researcher"
    assert result["requiredLaneSuccessCount"] == 2
    assert result["blockers"] == []


def test_x_profile_readiness_blocks_login_challenge_and_blank_success(
    tmp_path: Path,
) -> None:
    profile_dir = tmp_path / "x-profile"
    profile_dir.mkdir()
    payload = _healthy_payload()
    payload["home_feed"] = {
        "status": "pass",
        "diagnostics": {
            "actual_url": "https://x.com/home",
            "page_text_length": 0,
            "needs_login": False,
            "captcha_likely": False,
        },
        "items": [],
    }
    payload["following"]["diagnostics"]["captcha_likely"] = True

    result = evaluate_x_profile_readiness(payload, profile_dir=profile_dir)

    assert result["status"] == "blocked"
    assert result["ready"] is False
    assert result["requiredLaneSuccessCount"] == 0
    assert {item["reason"] for item in result["blockers"]} == {
        "blank_page",
        "challenge_page",
    }


def test_x_profile_readiness_reports_missing_profile_without_browser_launch(
    tmp_path: Path,
) -> None:
    result = evaluate_x_profile_readiness({}, profile_dir=tmp_path / "missing")

    assert result["status"] == "blocked"
    assert result["ready"] is False
    assert result["blockers"] == [
        {"lane": "profile", "reason": "profile_directory_missing"}
    ]


def test_public_x_manifest_contains_only_canonical_public_status_urls() -> None:
    payload = _healthy_payload()

    manifest = build_public_x_verification_manifest(payload)
    serialized = json.dumps(manifest, ensure_ascii=False)

    assert manifest["status"] == "pass"
    assert manifest["publicCandidateCount"] == 2
    assert manifest["items"] == [
        {
            "canonicalUrl": "https://x.com/drfeifei/status/2082137344547963269",
            "authorHandle": "drfeifei",
            "statusId": "2082137344547963269",
            "requiresPublicVerification": True,
            "contentIncluded": False,
        },
        {
            "canonicalUrl": "https://x.com/karpathy/status/2083749667410727319",
            "authorHandle": "karpathy",
            "statusId": "2083749667410727319",
            "requiresPublicVerification": True,
            "contentIncluded": False,
        },
    ]
    assert manifest["privacy"]["privateContentIncluded"] is False
    assert "private personalized body" not in serialized
    assert "private reply" not in serialized
    assert "bookmark" not in serialized.lower()


def test_public_following_seed_verifies_identity_and_stops_when_count_is_complete() -> None:
    calls: list[str] = []

    def fetch_json(url: str) -> dict:
        calls.append(url)
        if "/2/profile/" not in url:
            return {
                "code": 200,
                "user": {
                    "id": "1597898625761177600",
                    "screen_name": "Georgelm8",
                    "name": "Georgelm",
                    "following": 3,
                    "protected": False,
                },
            }
        if "cursor=" not in url:
            return {
                "code": 200,
                "results": [
                    {"id": "1", "screen_name": "drfeifei", "name": "Fei-Fei Li"},
                    {"id": "2", "screen_name": "karpathy", "name": "Andrej Karpathy"},
                ],
                "cursor": {"bottom": "next-page"},
            }
        return {
            "code": 200,
            "results": [
                {"id": "3", "screen_name": "OpenAI", "name": "OpenAI"},
            ],
            "cursor": {"bottom": "unused-cursor"},
        }

    seed = fetch_public_following_seed(
        "@Georgelm8",
        fetch_json=fetch_json,
        captured_at="2026-08-31T08:00:00Z",
    )

    assert seed["status"] == "pass"
    assert seed["mode"] == "personalized_public_fallback"
    assert seed["profile"]["handle"] == "Georgelm8"
    assert seed["expectedFollowingCount"] == 3
    assert seed["retrievedFollowingCount"] == 3
    assert seed["complete"] is True
    assert seed["pageCount"] == 2
    assert [item["screenName"] for item in seed["accounts"]] == [
        "drfeifei",
        "karpathy",
        "OpenAI",
    ]
    assert len(calls) == 3


def test_public_following_seed_rejects_a_different_profile_identity() -> None:
    def fetch_json(_url: str) -> dict:
        return {
            "code": 200,
            "user": {
                "id": "other",
                "screen_name": "GeorgemengMeng",
                "following": 1,
            },
        }

    with pytest.raises(ValueError, match="profile_identity_mismatch"):
        fetch_public_following_seed("Georgelm8", fetch_json=fetch_json)


def test_public_following_seed_marks_a_stalled_cursor_partial_without_looping() -> None:
    following_calls = 0

    def fetch_json(url: str) -> dict:
        nonlocal following_calls
        if "/2/profile/" not in url:
            return {
                "code": 200,
                "user": {
                    "id": "1597898625761177600",
                    "screen_name": "Georgelm8",
                    "following": 5,
                },
            }
        following_calls += 1
        return {
            "code": 200,
            "results": [
                {"id": "1", "screen_name": "drfeifei", "name": "Fei-Fei Li"},
            ],
            "cursor": {"bottom": "same-cursor"},
        }

    seed = fetch_public_following_seed("Georgelm8", fetch_json=fetch_json)

    assert seed["status"] == "partial"
    assert seed["complete"] is False
    assert seed["stopReason"] == "cursor_stalled"
    assert following_calls == 2


def test_public_following_manifest_separates_tracked_research_and_noise() -> None:
    seed = {
        "status": "pass",
        "mode": "personalized_public_fallback",
        "capturedAt": "2026-08-31T08:00:00Z",
        "profile": {"id": "user-1", "handle": "Georgelm8"},
        "accounts": [
            {
                "id": "1",
                "screenName": "drfeifei",
                "name": "Fei-Fei Li",
                "description": "Professor and CEO working on AI and spatial intelligence",
                "url": "https://x.com/drfeifei",
            },
            {
                "id": "2",
                "screenName": "newresearcher",
                "name": "New Researcher",
                "description": "PhD researcher in machine learning, LLM agents, and robotics",
                "url": "https://x.com/newresearcher",
            },
            {
                "id": "3",
                "screenName": "cointrader",
                "name": "Coin Trader",
                "description": "Crypto trades and token charts",
                "url": "https://x.com/cointrader",
            },
        ],
    }

    manifest = build_public_following_candidate_manifest(
        seed,
        tracked_handles={"drfeifei": "person_feifei"},
    )

    assert manifest["status"] == "pass"
    assert manifest["mode"] == "personalized_public_fallback"
    assert manifest["accountCount"] == 3
    assert manifest["matchedTargetCount"] == 1
    assert manifest["researchCandidateCount"] == 1
    assert manifest["noiseCount"] == 1
    assert manifest["matchedTargets"] == [
        {
            "entityId": "person_feifei",
            "screenName": "drfeifei",
            "sourceUrl": "https://x.com/drfeifei",
            "relationship": "user_public_following",
        }
    ]
    candidate = manifest["researchCandidates"][0]
    assert candidate["screenName"] == "newresearcher"
    assert candidate["requiresPublicVerification"] is True
    assert candidate["promotionEligible"] is False
    assert candidate["trustCeiling"] == "discovery_only"
    assert "cointrader" not in json.dumps(
        manifest["researchCandidates"], ensure_ascii=False
    )


def test_public_following_candidate_type_uses_identity_not_bio_affiliation() -> None:
    seed = {
        "status": "pass",
        "mode": "personalized_public_fallback",
        "capturedAt": "2026-08-31T08:00:00Z",
        "profile": {"id": "user-1", "handle": "Georgelm8"},
        "accounts": [
            {
                "id": "1",
                "screenName": "DrJimFan",
                "name": "Jim Fan",
                "description": "NVIDIA Director of Robotics and GEAR lab co-lead. Stanford PhD.",
                "url": "https://x.com/DrJimFan",
            },
            {
                "id": "2",
                "screenName": "seb_ruder",
                "name": "Sebastian Ruder",
                "description": "Research Scientist at Meta AI; ex Google DeepMind",
                "url": "https://x.com/seb_ruder",
            },
            {
                "id": "3",
                "screenName": "GoogleDeepMind",
                "name": "Google DeepMind",
                "description": "Building AI responsibly to solve complex problems",
                "url": "https://x.com/GoogleDeepMind",
            },
            {
                "id": "4",
                "screenName": "OpenAI",
                "name": "OpenAI",
                "description": "Ensuring AGI benefits all of humanity",
                "url": "https://x.com/OpenAI",
            },
        ],
    }

    manifest = build_public_following_candidate_manifest(seed, tracked_handles={})
    types = {
        item["screenName"]: item["candidateEntityType"]
        for item in manifest["researchCandidates"]
    }

    assert types == {
        "DrJimFan": "person",
        "seb_ruder": "person",
        "GoogleDeepMind": "lab",
        "OpenAI": "lab",
    }


def test_public_following_projection_keeps_candidates_out_of_target_profiles(
    tmp_path: Path,
) -> None:
    database = init_sqlite(tmp_path / "following.sqlite")
    connection = sqlite3.connect(database)
    manifest = {
        "status": "pass",
        "mode": "personalized_public_fallback",
        "capturedAt": "2026-08-31T08:00:00Z",
        "profile": {"id": "user-1", "handle": "Georgelm8"},
        "matchedTargets": [
            {
                "entityId": "person_feifei",
                "screenName": "drfeifei",
                "sourceUrl": "https://x.com/drfeifei",
                "relationship": "user_public_following",
            }
        ],
        "researchCandidates": [
            {
                "candidateEntityId": "candidate_x_newresearcher",
                "screenName": "newresearcher",
                "name": "New Researcher",
                "sourceUrl": "https://x.com/newresearcher",
                "relevanceScore": 0.9,
                "relevanceReasons": ["research_role", "ai_topic"],
                "requiresPublicVerification": True,
                "promotionEligible": False,
                "trustCeiling": "discovery_only",
            }
        ],
    }

    receipt = project_public_following_seed(connection, manifest)

    assert receipt["status"] == "pass"
    assert receipt["matchedTargetCount"] == 1
    assert receipt["researchCandidateCount"] == 1
    rows = connection.execute(
        """
        SELECT target_entity_id, status, trust_ceiling, raw_json
        FROM source_discovery_candidates_v2
        ORDER BY target_entity_id
        """
    ).fetchall()
    assert [(row[0], row[1], row[2]) for row in rows] == [
        ("candidate_x_newresearcher", "candidate", "discovery_only"),
        ("person_feifei", "matched_existing", "verified_public_profile"),
    ]
    candidate_raw = json.loads(rows[0][3])
    assert candidate_raw["requiresPublicVerification"] is True
    assert candidate_raw["promotionEligible"] is False
    assert connection.execute(
        "SELECT COUNT(*) FROM entity_profiles_v2"
    ).fetchone()[0] == 0
    corrected = {
        **manifest,
        "capturedAt": "2026-08-31T09:00:00Z",
        "researchCandidates": [
            {
                **manifest["researchCandidates"][0],
                "candidateEntityType": "lab",
            }
        ],
    }
    project_public_following_seed(connection, corrected)
    assert connection.execute(
        """
        SELECT target_entity_type
        FROM source_discovery_candidates_v2
        WHERE target_entity_id='candidate_x_newresearcher'
        """
    ).fetchone()[0] == "lab"
    connection.close()


def test_tracked_x_handle_map_reuses_the_existing_target_registry(tmp_path: Path) -> None:
    database = init_sqlite(tmp_path / "tracked.sqlite")
    connection = sqlite3.connect(database)
    repo_root = Path(__file__).resolve().parents[1]
    sync_target_radar_registry(connection, repo_root=repo_root)

    handles = tracked_x_handle_map(connection)

    assert handles["drfeifei"] == "person_fei_fei_li"
    assert handles["karpathy"] == "person_andrej_karpathy"
    assert len(handles) >= 17
    connection.close()


def test_public_following_cli_replays_a_seed_and_projects_candidates(
    tmp_path: Path,
) -> None:
    database = init_sqlite(tmp_path / "cli.sqlite")
    connection = sqlite3.connect(database)
    repo_root = Path(__file__).resolve().parents[1]
    sync_target_radar_registry(connection, repo_root=repo_root)
    connection.close()
    seed_path = tmp_path / "seed.json"
    raw_output = tmp_path / "raw.json"
    manifest_output = tmp_path / "manifest.json"
    projection_output = tmp_path / "projection.json"
    seed_path.write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "status": "pass",
                "mode": "personalized_public_fallback",
                "capturedAt": "2026-08-31T08:00:00Z",
                "profile": {
                    "id": "1597898625761177600",
                    "handle": "Georgelm8",
                    "name": "Georgelm",
                },
                "expectedFollowingCount": 2,
                "retrievedFollowingCount": 2,
                "complete": True,
                "pageCount": 1,
                "stopReason": "expected_count_reached",
                "accounts": [
                    {
                        "id": "1",
                        "screenName": "drfeifei",
                        "name": "Fei-Fei Li",
                        "description": "AI professor",
                        "url": "https://x.com/drfeifei",
                    },
                    {
                        "id": "2",
                        "screenName": "newresearcher",
                        "name": "New Researcher",
                        "description": "PhD researcher in machine learning and agents",
                        "url": "https://x.com/newresearcher",
                    },
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    completed = subprocess.run(
        [
            sys.executable,
            str(repo_root / "scripts" / "target_radar_x_bridge.py"),
            "public-following",
            "--handle",
            "Georgelm8",
            "--database",
            str(database),
            "--seed-input",
            str(seed_path),
            "--raw-output",
            str(raw_output),
            "--manifest-output",
            str(manifest_output),
            "--projection-output",
            str(projection_output),
        ],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
    assert json.loads(raw_output.read_text(encoding="utf-8"))[
        "retrievedFollowingCount"
    ] == 2
    manifest = json.loads(manifest_output.read_text(encoding="utf-8"))
    assert manifest["matchedTargetCount"] == 1
    assert manifest["researchCandidateCount"] == 1
    projection = json.loads(projection_output.read_text(encoding="utf-8"))
    assert projection["formalTargetProfilesCreated"] == 0
    connection = sqlite3.connect(database)
    assert connection.execute(
        "SELECT COUNT(*) FROM source_discovery_candidates_v2"
    ).fetchone()[0] == 2
    connection.close()


def test_project_public_following_cli_accepts_only_the_sanitized_manifest(
    tmp_path: Path,
) -> None:
    database = init_sqlite(tmp_path / "projection-only.sqlite")
    connection = sqlite3.connect(database)
    repo_root = Path(__file__).resolve().parents[1]
    sync_target_radar_registry(connection, repo_root=repo_root)
    connection.close()
    manifest_path = tmp_path / "sanitized-manifest.json"
    projection_output = tmp_path / "projection.json"
    manifest_path.write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "status": "pass",
                "mode": "personalized_public_fallback",
                "capturedAt": "2026-08-31T08:00:00Z",
                "profile": {"id": "1597898625761177600", "handle": "Georgelm8"},
                "matchedTargetCount": 1,
                "researchCandidateCount": 1,
                "noiseCount": 49,
                "matchedTargets": [
                    {
                        "entityId": "person_andrej_karpathy",
                        "screenName": "karpathy",
                        "sourceUrl": "https://x.com/karpathy",
                        "relationship": "user_public_following",
                    }
                ],
                "researchCandidates": [
                    {
                        "candidateId": "candidate_x_newresearcher",
                        "candidateEntityType": "person",
                        "screenName": "newresearcher",
                        "name": "New Researcher",
                        "description": "Machine learning researcher",
                        "sourceUrl": "https://x.com/newresearcher",
                        "requiresPublicVerification": True,
                        "promotionEligible": False,
                        "trustCeiling": "discovery_only",
                    }
                ],
                "privacy": {"privateContentIncluded": False},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    completed = subprocess.run(
        [
            sys.executable,
            str(repo_root / "scripts" / "target_radar_x_bridge.py"),
            "project-public-following",
            "--database",
            str(database),
            "--manifest-input",
            str(manifest_path),
            "--projection-output",
            str(projection_output),
        ],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
    receipt = json.loads(completed.stdout)
    assert receipt["formalTargetProfilesCreated"] == 0
    assert receipt["automaticPromotions"] == 0
    assert "rawOutput" not in receipt
    projection = json.loads(projection_output.read_text(encoding="utf-8"))
    assert projection["matchedTargetCount"] == 1
    connection = sqlite3.connect(database)
    assert connection.execute(
        "SELECT COUNT(*) FROM source_discovery_candidates_v2"
    ).fetchone()[0] == 2
    connection.close()
