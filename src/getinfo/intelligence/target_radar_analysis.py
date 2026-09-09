from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from getinfo.intelligence.ai_agents import run_ai_json_agent
from getinfo.intelligence.target_radar import build_target_radar_daily_snapshot
from getinfo.utils import write_json


PRIMARY_OUTPUT_CONTRACT = {
    "items": [
        {
            "eventId": "event id from the evidence pack",
            "factSummary": "source-bounded factual summary",
            "factSummaryZh": "fluent Chinese translation that preserves key English terms in parentheses",
            "significance": "why it matters and what changed",
            "significanceZh": "fluent Chinese translation that preserves key English terms in parentheses",
            "evidenceBoundary": "one concise sentence stating what the supplied evidence cannot establish",
            "evidenceBoundaryZh": "fluent Chinese translation of the evidence boundary",
            "relationshipSignals": ["grounded relationship or related target"],
            "confidence": 0.0,
            "sourceUrls": ["public source URL"],
        }
    ],
    "crossSignals": [
        {
            "claim": "cross-target pattern",
            "eventIds": ["supporting event id"],
            "confidence": 0.0,
        }
    ],
    "unresolvedGaps": ["bounded evidence gap"],
}

REVIEW_OUTPUT_CONTRACT = {
    "verdict": "pass|repair_required|blocked",
    "itemReviews": [
        {
            "eventId": "reviewed event id",
            "status": "supported|overstated|unsupported|unclear",
            "notes": "bounded public-evidence review",
        }
    ],
    "unsupportedClaims": ["claim that is not supported by supplied public evidence"],
}


def _ai_status(payload: dict[str, Any], *, provider: str) -> dict[str, Any]:
    ai = payload.get("_ai") if isinstance(payload.get("_ai"), dict) else {}
    passed = str(ai.get("status") or "") == "pass"
    return {
        "status": "verified" if passed else "unavailable",
        "provider": str(ai.get("provider") or provider),
        "model": str(ai.get("model") or ""),
        "reason": "" if passed else str(ai.get("error") or ai.get("status") or "not_completed"),
    }


def _merge_primary_batches(batches: list[dict[str, Any]]) -> dict[str, Any]:
    items_by_event: dict[str, dict[str, Any]] = {}
    cross_signals: list[dict[str, Any]] = []
    unresolved_gaps: list[str] = []
    batch_ai = [
        batch.get("_ai") if isinstance(batch.get("_ai"), dict) else {}
        for batch in batches
    ]
    for batch in batches:
        for item in batch.get("items", []):
            if isinstance(item, dict) and item.get("eventId"):
                items_by_event[str(item["eventId"])] = item
        cross_signals.extend(
            item
            for item in batch.get("crossSignals", [])
            if isinstance(item, dict)
        )
        unresolved_gaps.extend(
            str(item)
            for item in batch.get("unresolvedGaps", [])
            if str(item).strip()
        )
    passed = bool(batch_ai) and all(
        str(item.get("status") or "") == "pass" for item in batch_ai
    )
    first_ai = next((item for item in batch_ai if item), {})
    failures = [
        str(item.get("error") or item.get("status") or "unknown")
        for item in batch_ai
        if str(item.get("status") or "") != "pass"
    ]
    merged_ai = {
        **first_ai,
        "status": "pass" if passed else "partial",
        "batchCount": len(batches),
    }
    if failures:
        merged_ai["error"] = "partial_primary_batches:" + ";".join(failures)
    return {
        "items": list(items_by_event.values()),
        "crossSignals": cross_signals,
        "unresolvedGaps": list(dict.fromkeys(unresolved_gaps)),
        "_ai": merged_ai,
    }


def analyze_target_radar_daily(
    connection: sqlite3.Connection,
    *,
    artifact_dir: str | Path,
    run_id: str,
    now: str | None = None,
    selection_limit: int = 20,
    selection_minimum: int = 15,
    analysis_batch_size: int = 5,
) -> dict[str, Any]:
    """Run one strong synthesis and one public-only independent review."""

    output_dir = Path(artifact_dir).expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    snapshot = build_target_radar_daily_snapshot(
        connection,
        now=now,
        selection_limit=selection_limit,
        selection_minimum=selection_minimum,
    )
    evidence_items = [
        {
            "eventId": item["id"],
            "targetId": item["targetId"],
            "targetName": item["targetName"],
            "targetType": item["targetType"],
            "targetBucket": item["targetBucket"],
            "role": item["role"],
            "scope": item["scope"],
            "title": item["title"],
            "summary": item.get("summary") or "",
            "sourceUrl": item["url"],
            "sourceId": item["sourceId"],
            "publishedAt": item["publishedAt"],
            "observedAt": item["observedAt"],
            "timestampBasis": item["timestampBasis"],
            "bindingConfidence": item["confidence"],
        }
        for item in snapshot["selectedActivity"]
    ]
    public_evidence = {
        "privacy_scope": "public",
        "privateEvidenceIncluded": False,
        "date": snapshot["date"],
        "timezone": snapshot["timezone"],
        "activities": evidence_items,
        "rules": {
            "citeOnlySuppliedUrls": True,
            "distinguishPublishedFromObservedTime": True,
            "doNotInventMissingContext": True,
        },
    }
    batch_size = max(1, int(analysis_batch_size))
    evidence_batches = [
        evidence_items[index : index + batch_size]
        for index in range(0, len(evidence_items), batch_size)
    ]
    primary_batches = []
    primary_task = (
        "Synthesize the supplied Target Radar activities as a research editor. "
        "For every item, write natural reader prose rather than audit-template prose. "
        "The fact summary should say who did what, when, through which artifact, and any reported result; "
        "the significance should name the concrete mechanism, research direction, or decision that changed. "
        "Do not begin reader-facing prose with canned labels such as 'Source-bounded fact', "
        "'Editorial significance', 'not forecast', or 'the supplied material'. Put evidence limitations only "
        "in evidenceBoundary. Separate fact from significance and relationship inference. "
        "Return both the original English analysis and a fluent Chinese reading version. In the Chinese version, "
        "preserve key English technical terms, model names, method names, and operations in parentheses. "
        "Use only supplied public URLs, preserve uncertainty, and never imply that fetched-at means published-at."
    )
    for batch_index, activities in enumerate(evidence_batches, start=1):
        primary_batches.append(
            run_ai_json_agent(
                agent_id="target_radar_synthesis_agent",
                task=(
                    f"{primary_task} This is item batch {batch_index} of "
                    f"{len(evidence_batches)}; return one item for every supplied activity."
                ),
                evidence_pack={
                    **public_evidence,
                    "activities": activities,
                    "batch": {
                        "index": batch_index,
                        "count": len(evidence_batches),
                        "itemCount": len(activities),
                    },
                },
                output_contract=PRIMARY_OUTPUT_CONTRACT,
                artifact_dir=output_dir,
                run_id=f"{run_id}-primary-{batch_index:02d}",
                mode="dynamic",
                fallback={"items": [], "crossSignals": [], "unresolvedGaps": []},
                timeout=300,
            )
        )
    primary = _merge_primary_batches(primary_batches)
    review = run_ai_json_agent(
        agent_id="target_radar_public_review_agent",
        task=(
            "Independently audit the proposed synthesis against the supplied public evidence. "
            "Flag unsupported or overstated claims. Private personalized evidence is absent and must not be requested."
        ),
        evidence_pack={
            **public_evidence,
            "primarySynthesis": {
                key: primary.get(key)
                for key in ("items", "crossSignals", "unresolvedGaps")
            },
        },
        output_contract=REVIEW_OUTPUT_CONTRACT,
        artifact_dir=output_dir,
        run_id=run_id,
        mode="dynamic",
        fallback={"verdict": "blocked", "itemReviews": [], "unsupportedClaims": []},
        timeout=240,
    )
    provider_status = {
        "cpa": _ai_status(primary, provider="cpa_chatgpt"),
        "review": _ai_status(review, provider="deepseek"),
        "privacy": {
            "privateEvidenceSentToDeepSeek": False,
            "privateEvidenceSentToExternalReview": False,
            "evidenceScope": "public_only",
        },
    }
    provider_status["deepseek"] = provider_status["review"]
    primary_passed = provider_status["cpa"]["status"] == "verified"
    review_passed = provider_status["review"]["status"] == "verified"
    result = {
        "status": "pass" if primary_passed else "degraded",
        "analysisStatus": "complete" if primary_passed and review_passed else "degraded",
        "snapshotStatus": snapshot["status"],
        "selectedActivityCount": snapshot["selectedActivityCount"],
        "providerStatus": provider_status,
        "primary": primary,
        "review": review,
        "privateEvidenceSentToDeepSeek": False,
    }
    write_json(output_dir / "target-radar-analysis.json", result)
    return result
