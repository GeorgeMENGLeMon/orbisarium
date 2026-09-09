from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse
from zoneinfo import ZoneInfo


_X_HOSTS = {"x.com", "www.x.com", "twitter.com", "www.twitter.com"}
_STATUS_PATH = re.compile(r"^/([A-Za-z0-9_]{1,32})/status/(\d+)(?:/)?$")
_X_HANDLE = re.compile(r"^[A-Za-z0-9_]{1,15}$")
_DEFAULT_FX_API_BASE = "https://api.fxtwitter.com"
_RESEARCH_TOPIC_TERMS = (
    "artificial intelligence",
    "machine learning",
    "deep learning",
    "foundation model",
    "language model",
    "world model",
    "computer vision",
    "data science",
    "generative ai",
    "robotics",
    "neural",
    "pytorch",
    "hugging face",
    "openai",
    "anthropic",
    "deepmind",
    "llm",
    "nlp",
    "agent",
    " ai ",
)
_RESEARCH_ROLE_TERMS = (
    "researcher",
    "research scientist",
    "research engineer",
    "professor",
    "phd",
    "postdoc",
    "scientist",
    "faculty",
    "research lab",
    "research group",
    "research company",
    "ai research",
)
_RESEARCH_INSTITUTION_TERMS = (
    "stanford",
    "berkeley",
    "mit ",
    "university",
    "carnegie mellon",
    "nvidia",
    "meta ai",
    "microsoft research",
    "google brain",
    "sakana",
    "langchain",
)


def _truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def _default_fetch_json(url: str) -> dict[str, Any]:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "GetInformation/TargetRadar/1.0"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        payload = json.load(response)
    if not isinstance(payload, dict):
        raise ValueError("public_following_response_not_an_object")
    return payload


def _public_account(item: dict[str, Any]) -> dict[str, Any] | None:
    handle = str(item.get("screen_name") or item.get("screenName") or "").strip()
    if not _X_HANDLE.fullmatch(handle):
        return None
    return {
        "id": str(item.get("id") or ""),
        "screenName": handle,
        "name": str(item.get("name") or handle),
        "description": str(item.get("description") or ""),
        "url": str(item.get("url") or f"https://x.com/{handle}"),
        "protected": bool(item.get("protected")),
        "followers": int(item.get("followers") or 0),
        "following": int(item.get("following") or 0),
        "statuses": int(item.get("statuses") or 0),
        "verification": (
            item.get("verification")
            if isinstance(item.get("verification"), dict)
            else {}
        ),
    }


def fetch_public_following_seed(
    handle: str,
    *,
    fetch_json: Callable[[str], dict[str, Any]] = _default_fetch_json,
    api_base: str = _DEFAULT_FX_API_BASE,
    page_size: int = 100,
    max_pages: int = 10,
    captured_at: str | None = None,
) -> dict[str, Any]:
    """Read a public Following graph without browser state or X cookies."""

    normalized_handle = str(handle or "").strip().lstrip("@")
    if not _X_HANDLE.fullmatch(normalized_handle):
        raise ValueError("invalid_x_handle")
    base = str(api_base).rstrip("/")
    encoded_handle = urllib.parse.quote(normalized_handle, safe="")
    profile_payload = fetch_json(f"{base}/{encoded_handle}")
    profile = (
        profile_payload.get("user")
        if isinstance(profile_payload.get("user"), dict)
        else {}
    )
    actual_handle = str(profile.get("screen_name") or "").strip()
    if actual_handle.casefold() != normalized_handle.casefold():
        raise ValueError(
            f"profile_identity_mismatch:{normalized_handle}:{actual_handle or 'missing'}"
        )
    expected_count = max(0, int(profile.get("following") or 0))
    capped_page_size = max(1, min(int(page_size), 100))
    capped_pages = max(1, min(int(max_pages), 50))
    accounts: list[dict[str, Any]] = []
    seen_accounts: set[str] = set()
    seen_cursors: set[str] = set()
    cursor = ""
    stop_reason = "max_pages_reached"
    page_count = 0
    complete = expected_count == 0

    for _ in range(capped_pages):
        query = {"count": str(capped_page_size)}
        if cursor:
            query["cursor"] = cursor
        url = (
            f"{base}/2/profile/{encoded_handle}/following?"
            f"{urllib.parse.urlencode(query)}"
        )
        page = fetch_json(url)
        page_count += 1
        raw_results = page.get("results") if isinstance(page.get("results"), list) else []
        for raw in raw_results:
            if not isinstance(raw, dict):
                continue
            account = _public_account(raw)
            if account is None:
                continue
            dedupe_key = str(account["id"] or account["screenName"]).casefold()
            if dedupe_key in seen_accounts:
                continue
            seen_accounts.add(dedupe_key)
            accounts.append(account)
        if expected_count and len(accounts) >= expected_count:
            complete = True
            stop_reason = "expected_count_reached"
            break
        if not raw_results:
            complete = len(accounts) >= expected_count
            stop_reason = "empty_page"
            break
        bottom = page.get("cursor") if isinstance(page.get("cursor"), dict) else {}
        next_cursor = str(bottom.get("bottom") or "").strip()
        if not next_cursor:
            complete = len(accounts) >= expected_count
            stop_reason = "cursor_exhausted"
            break
        if next_cursor in seen_cursors:
            complete = False
            stop_reason = "cursor_stalled"
            break
        seen_cursors.add(next_cursor)
        cursor = next_cursor

    captured = captured_at or datetime.now(tz=ZoneInfo("UTC")).isoformat()
    return {
        "schemaVersion": 1,
        "status": "pass" if complete else "partial",
        "mode": "personalized_public_fallback",
        "capturedAt": captured,
        "profile": {
            "id": str(profile.get("id") or ""),
            "handle": actual_handle,
            "name": str(profile.get("name") or actual_handle),
            "url": f"https://x.com/{actual_handle}",
            "protected": bool(profile.get("protected")),
        },
        "expectedFollowingCount": expected_count,
        "retrievedFollowingCount": len(accounts),
        "complete": complete,
        "pageCount": page_count,
        "stopReason": stop_reason,
        "accounts": accounts,
        "provenance": {
            "source": "public_following_api",
            "requiresPublicVerification": True,
            "browserCookiesUsed": False,
            "privateHomeRead": False,
            "privateBookmarksRead": False,
        },
    }


def _research_relevance(account: dict[str, Any]) -> tuple[float, list[str]]:
    text = f" {account.get('name', '')} {account.get('description', '')} ".casefold()
    reasons: list[str] = []
    score = 0.0
    if any(term in text for term in _RESEARCH_TOPIC_TERMS):
        score += 0.5
        reasons.append("ai_topic")
    if any(term in text for term in _RESEARCH_ROLE_TERMS):
        score += 0.35
        reasons.append("research_role")
    if any(term in text for term in _RESEARCH_INSTITUTION_TERMS):
        score += 0.25
        reasons.append("research_institution")
    return min(1.0, round(score, 3)), reasons


def _candidate_entity_type(account: dict[str, Any]) -> str:
    identity = (
        f" {account.get('name', '')} {account.get('screenName', '')} "
    ).casefold()
    organizational = (
        " research",
        " lab",
        " group",
        " company",
        " foundation",
        " community",
        " institute",
        " university",
        "openai",
        "anthropic",
        "deepmind",
        "pytorch",
        "hugging face",
        "ai at meta",
        "deeplearning.ai",
        "kimi.ai",
    )
    return "lab" if any(marker in identity for marker in organizational) else "person"


def build_public_following_candidate_manifest(
    seed: dict[str, Any],
    *,
    tracked_handles: dict[str, str],
) -> dict[str, Any]:
    """Convert a public graph into matched targets and discovery-only candidates."""

    accounts = seed.get("accounts") if isinstance(seed.get("accounts"), list) else []
    tracked = {
        str(handle).casefold(): str(entity_id)
        for handle, entity_id in tracked_handles.items()
        if handle and entity_id
    }
    matched: list[dict[str, Any]] = []
    candidates: list[dict[str, Any]] = []
    noise_count = 0
    for account in accounts:
        if not isinstance(account, dict):
            noise_count += 1
            continue
        handle = str(account.get("screenName") or "").strip()
        source_url = str(account.get("url") or f"https://x.com/{handle}")
        entity_id = tracked.get(handle.casefold())
        if entity_id:
            matched.append(
                {
                    "entityId": entity_id,
                    "screenName": handle,
                    "sourceUrl": source_url,
                    "relationship": "user_public_following",
                }
            )
            continue
        relevance, reasons = _research_relevance(account)
        if relevance < 0.5:
            noise_count += 1
            continue
        candidate_id = "candidate_x_" + re.sub(
            r"[^a-z0-9_]+", "_", handle.casefold()
        ).strip("_")
        candidates.append(
            {
                "candidateEntityId": candidate_id,
                "candidateEntityType": _candidate_entity_type(account),
                "screenName": handle,
                "name": str(account.get("name") or handle),
                "description": str(account.get("description") or ""),
                "sourceUrl": source_url,
                "relevanceScore": relevance,
                "relevanceReasons": reasons,
                "requiresPublicVerification": True,
                "promotionEligible": False,
                "trustCeiling": "discovery_only",
            }
        )
    matched.sort(key=lambda item: str(item["screenName"]).casefold())
    candidates.sort(
        key=lambda item: (-float(item["relevanceScore"]), str(item["screenName"]).casefold())
    )
    profile = seed.get("profile") if isinstance(seed.get("profile"), dict) else {}
    return {
        "schemaVersion": 1,
        "status": "pass" if seed.get("status") == "pass" else "partial",
        "mode": "personalized_public_fallback",
        "capturedAt": str(seed.get("capturedAt") or ""),
        "profile": profile,
        "accountCount": len(accounts),
        "matchedTargetCount": len(matched),
        "researchCandidateCount": len(candidates),
        "noiseCount": noise_count,
        "matchedTargets": matched,
        "researchCandidates": candidates,
        "privacy": {
            "scope": "public_profiles_only",
            "privateContentIncluded": False,
            "rawPersonalizedDataUploaded": False,
        },
        "promotionPolicy": {
            "automaticPromotion": False,
            "requiresOfficialIdentitySource": True,
            "requiresResearchArtifact": True,
            "requiresIndependentCrossValidation": True,
            "requiresRepeatedSuccessfulCapture": True,
        },
    }


def tracked_x_handle_map(connection: sqlite3.Connection) -> dict[str, str]:
    """Return the governed Target Radar X identity map without creating entities."""

    rows = connection.execute(
        """
        SELECT channel.handle, channel.entity_id
        FROM entity_profile_channels_v2 channel
        JOIN entity_profiles_v2 profile ON profile.entity_id=channel.entity_id
        WHERE channel.channel_type='x'
          AND channel.handle IS NOT NULL
          AND TRIM(channel.handle) <> ''
          AND profile.entity_type IN ('person', 'lab')
        ORDER BY channel.entity_id, channel.id
        """
    ).fetchall()
    result: dict[str, str] = {}
    for row in rows:
        handle = str(row[0]).strip().lstrip("@").casefold()
        if handle:
            result.setdefault(handle, str(row[1]))
    return result


def _discovery_id(parent_entity_id: str, target_entity_id: str, edge_type: str) -> str:
    digest = hashlib.sha256(
        f"{parent_entity_id}\0{target_entity_id}\0{edge_type}".encode("utf-8")
    ).hexdigest()[:32]
    return f"source_discovery_{digest}"


def _upsert_following_discovery(
    connection: sqlite3.Connection,
    *,
    parent_entity_id: str,
    target_entity_id: str,
    target_entity_type: str,
    display_name: str,
    source_url: str,
    status: str,
    trust_ceiling: str,
    expected_information_gain: float,
    captured_at: str,
    raw: dict[str, Any],
) -> None:
    edge_type = "user_public_following"
    discovery_id = _discovery_id(parent_entity_id, target_entity_id, edge_type)
    evidence_id = f"public_following:{parent_entity_id}:{target_entity_id}"
    now = captured_at or datetime.now(tz=ZoneInfo("UTC")).isoformat()
    connection.execute(
        """
        INSERT INTO source_discovery_candidates_v2
          (id, parent_entity_id, target_entity_id, target_entity_type,
           display_name, edge_type, discovery_path_json, evidence_ids_json,
           source_url, expected_information_gain, source_gap_served, cost,
           trust_ceiling, status, created_at, updated_at, raw_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          target_entity_type=excluded.target_entity_type,
          display_name=excluded.display_name,
          source_url=excluded.source_url,
          expected_information_gain=excluded.expected_information_gain,
          trust_ceiling=excluded.trust_ceiling,
          status=excluded.status,
          updated_at=excluded.updated_at,
          raw_json=excluded.raw_json
        """,
        (
            discovery_id,
            parent_entity_id,
            target_entity_id,
            target_entity_type,
            display_name,
            edge_type,
            json.dumps(["personalized_public_fallback", edge_type]),
            json.dumps([evidence_id]),
            source_url,
            expected_information_gain,
            "personalized_interest_prior",
            1,
            trust_ceiling,
            status,
            now,
            now,
            json.dumps(raw, ensure_ascii=False, sort_keys=True),
        ),
    )


def project_public_following_seed(
    connection: sqlite3.Connection,
    manifest: dict[str, Any],
) -> dict[str, Any]:
    """Project only governed graph edges; never create formal target profiles."""

    if manifest.get("mode") != "personalized_public_fallback":
        raise ValueError("unsupported_following_manifest_mode")
    profile = manifest.get("profile") if isinstance(manifest.get("profile"), dict) else {}
    handle = str(profile.get("handle") or "").strip().lstrip("@")
    if not _X_HANDLE.fullmatch(handle):
        raise ValueError("following_manifest_profile_missing")
    parent_entity_id = f"user_x_{handle.casefold()}"
    captured_at = str(manifest.get("capturedAt") or "")
    matched = (
        manifest.get("matchedTargets")
        if isinstance(manifest.get("matchedTargets"), list)
        else []
    )
    candidates = (
        manifest.get("researchCandidates")
        if isinstance(manifest.get("researchCandidates"), list)
        else []
    )
    for item in matched:
        if not isinstance(item, dict):
            continue
        target_id = str(item.get("entityId") or "")
        entity = connection.execute(
            "SELECT entity_type FROM entities WHERE id=?", (target_id,)
        ).fetchone()
        entity_type = str(entity[0]) if entity is not None else "person"
        _upsert_following_discovery(
            connection,
            parent_entity_id=parent_entity_id,
            target_entity_id=target_id,
            target_entity_type=entity_type,
            display_name=str(item.get("screenName") or target_id),
            source_url=str(item.get("sourceUrl") or ""),
            status="matched_existing",
            trust_ceiling="verified_public_profile",
            expected_information_gain=1.0,
            captured_at=captured_at,
            raw={
                **item,
                "mode": "personalized_public_fallback",
                "requiresPublicVerification": False,
                "promotionEligible": False,
            },
        )
    for item in candidates:
        if not isinstance(item, dict):
            continue
        _upsert_following_discovery(
            connection,
            parent_entity_id=parent_entity_id,
            target_entity_id=str(item.get("candidateEntityId") or ""),
            target_entity_type=str(item.get("candidateEntityType") or "person"),
            display_name=str(item.get("name") or item.get("screenName") or ""),
            source_url=str(item.get("sourceUrl") or ""),
            status="candidate",
            trust_ceiling="discovery_only",
            expected_information_gain=float(item.get("relevanceScore") or 0.0),
            captured_at=captured_at,
            raw={**item, "mode": "personalized_public_fallback"},
        )
    connection.commit()
    return {
        "status": "pass",
        "mode": "personalized_public_fallback",
        "parentEntityId": parent_entity_id,
        "matchedTargetCount": len(matched),
        "researchCandidateCount": len(candidates),
        "formalTargetProfilesCreated": 0,
        "automaticPromotions": 0,
    }


def _lane_readiness(
    payload: dict[str, Any],
    *,
    lane: str,
    items_key: str,
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    block = payload.get(lane) if isinstance(payload.get(lane), dict) else {}
    diagnostics = (
        block.get("diagnostics")
        if isinstance(block.get("diagnostics"), dict)
        else {}
    )
    items = block.get(items_key) if isinstance(block.get(items_key), list) else []
    status = str(block.get("status") or "unknown").strip().lower()
    page_text_length = int(diagnostics.get("page_text_length") or 0)
    challenge = _truthy(diagnostics.get("captcha_likely")) or _truthy(
        diagnostics.get("blocked_verification")
    )
    login_required = (
        _truthy(diagnostics.get("needs_login"))
        or _truthy(diagnostics.get("blocked_login_required"))
        or (status.startswith("blocked") and not challenge)
    )
    blockers: list[dict[str, str]] = []
    if challenge:
        blockers.append({"lane": lane, "reason": "challenge_page"})
    elif login_required:
        blockers.append({"lane": lane, "reason": "login_required"})
    elif page_text_length < 120 and not items:
        blockers.append({"lane": lane, "reason": "blank_page"})
    elif not items:
        blockers.append({"lane": lane, "reason": "no_visible_items"})
    elif status not in {"pass", "passed"}:
        blockers.append({"lane": lane, "reason": "lane_not_passed"})
    return (
        {
            "lane": lane,
            "status": "pass" if not blockers else "blocked",
            "itemCount": len(items),
            "pageTextLength": page_text_length,
            "actualUrl": str(diagnostics.get("actual_url") or block.get("url") or ""),
        },
        blockers,
    )


def evaluate_x_profile_readiness(
    payload: dict[str, Any],
    *,
    profile_dir: str | Path,
) -> dict[str, Any]:
    """Evaluate a dedicated local X profile without exposing browser state."""

    profile_path = Path(profile_dir).expanduser()
    if not profile_path.is_dir():
        return {
            "status": "blocked",
            "ready": False,
            "profileDirectoryExists": False,
            "profileHandle": "",
            "requiredLaneSuccessCount": 0,
            "requiredLaneCount": 2,
            "lanes": [],
            "blockers": [
                {"lane": "profile", "reason": "profile_directory_missing"}
            ],
        }

    profile = payload.get("profile") if isinstance(payload.get("profile"), dict) else {}
    handle = str(profile.get("handle") or "").strip().lstrip("@")
    blockers: list[dict[str, str]] = []
    if not handle:
        blockers.append({"lane": "profile", "reason": "profile_identity_missing"})

    home, home_blockers = _lane_readiness(
        payload,
        lane="home_feed",
        items_key="items",
    )
    following, following_blockers = _lane_readiness(
        payload,
        lane="following",
        items_key="accounts",
    )
    blockers.extend(home_blockers)
    blockers.extend(following_blockers)
    lanes = [home, following]
    successes = sum(1 for lane in lanes if lane["status"] == "pass")
    ready = bool(handle) and successes == len(lanes) and not blockers
    return {
        "status": "pass" if ready else "blocked",
        "ready": ready,
        "profileDirectoryExists": True,
        "profileHandle": handle,
        "requiredLaneSuccessCount": successes,
        "requiredLaneCount": len(lanes),
        "lanes": lanes,
        "blockers": blockers,
    }


def _canonical_x_status_url(value: Any) -> tuple[str, str, str] | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        parsed = urlparse(raw)
    except ValueError:
        return None
    if parsed.scheme not in {"http", "https"} or parsed.hostname not in _X_HOSTS:
        return None
    match = _STATUS_PATH.match(parsed.path)
    if match is None:
        return None
    handle, status_id = match.groups()
    return f"https://x.com/{handle}/status/{status_id}", handle, status_id


def build_public_x_verification_manifest(payload: dict[str, Any]) -> dict[str, Any]:
    """Strip a local personalized feed down to public URLs requiring re-fetch."""

    home = payload.get("home_feed") if isinstance(payload.get("home_feed"), dict) else {}
    items = home.get("items") if isinstance(home.get("items"), list) else []
    candidates: dict[str, dict[str, Any]] = {}
    rejected_count = 0
    for item in items:
        if not isinstance(item, dict):
            rejected_count += 1
            continue
        parsed = _canonical_x_status_url(item.get("url"))
        if parsed is None:
            rejected_count += 1
            continue
        canonical_url, handle, status_id = parsed
        candidates[canonical_url] = {
            "canonicalUrl": canonical_url,
            "authorHandle": handle,
            "statusId": status_id,
            "requiresPublicVerification": True,
            "contentIncluded": False,
        }
    public_items = [candidates[key] for key in sorted(candidates)]
    return {
        "status": "pass",
        "schemaVersion": 1,
        "publicCandidateCount": len(public_items),
        "rejectedCandidateCount": rejected_count,
        "items": public_items,
        "privacy": {
            "scope": "public_url_candidates_only",
            "privateContentIncluded": False,
            "rawPersonalizedDataUploaded": False,
        },
    }
