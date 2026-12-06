"""Kernel heuristic value scoring & Hot/Warm/Cold tiering (Report §3.3.2).

Computes five interpretable, deterministic dimensions for every candidate item:
  1. I(x)  Source independence & primary weight (same-source clusters capped)
  2. R(x,Q) Match against watched entities, saved/bookmarked items, or active query
  3. dH(x) Discrepancy / qualifier / limitation signal (anti-echo-chamber)
  4. C(x)  Cross-domain graph bridging potential (multi-publisher / multi-kind edges)
  5. -lambda*Cost(x) Time decay & inspection cost penalty

Combines them into a fixed-weight ranking score in [0, 1], with no fitted
probability calibration. Thresholds assign Hot / Warm / Cold display tiers
and flag potential reheat candidates.
"""
from __future__ import annotations

from datetime import date
import math
import re
from typing import Any

from getinfo.workbench.stream_tools import tokens


DISCREPANCY_RE = re.compile(
    r"\b(?:limitation\w*|however|yet|whereas|does not|rather than|up to|between \d|subset|baseline|degrades|"
    r"without independent|not independent|unknown|missing|trade-off)\b|"
    r"局限|反例|未测量|仍缺|上限|口径|并非|不能说|没有报告|不是独立|假设",
    re.IGNORECASE,
)

PRIMARY_KIND_WEIGHT = {
    "paper": 1.0,
    "original": 0.92,
    "report": 0.72,
    "idea": 0.62,
}

HOT_THRESHOLD = 0.68
COLD_THRESHOLD = 0.44


def _parse_day(raw: str | None) -> date | None:
    if not raw:
        return None
    m = re.match(r"(\d{4}-\d{2}-\d{2})", str(raw))
    if not m:
        return None
    try:
        return date.fromisoformat(m.group(1))
    except ValueError:
        return None


def _sigmoid(z: float) -> float:
    return 1.0 / (1.0 + math.exp(-z))


def score_stream_items(
    items: list[dict[str, Any]],
    graph: dict[str, Any],
    state: dict[str, Any] | None = None,
    *,
    library_profiles: list[dict[str, Any]] | None = None,
    query: str = "",
    reference_day: date | None = None,
) -> dict[str, Any]:
    """Score all items across the 5 Kernel dimensions and assign Hot/Warm/Cold tiers."""
    state = state or {}
    saved_ids = set(state.get("savedIds") or [])
    bookmarked_ids = {b.get("itemId") for b in (state.get("bookmarks") or []) if isinstance(b, dict)}
    noted_ids = {n.get("itemId") for n in (state.get("notes") or []) if isinstance(n, dict)}
    edges = graph.get("edges") or []
    by_id = {item["id"]: item for item in items}

    # Build active interest token set from query, watched profiles, and user notes/saves
    focus_terms: set[str] = set(tokens(query)) if query.strip() else set()
    for prof in library_profiles or []:
        focus_terms.update(tokens(prof.get("name") or ""))
        for act in prof.get("activity") or []:
            focus_terms.update(tokens(act.get("title") or ""))
    for item in items:
        if item["id"] in saved_ids or item["id"] in noted_ids:
            focus_terms.update(tokens(item.get("title") or ""))

    dates = [d for item in items if (d := _parse_day(item.get("publishedAt"))) is not None]
    ref_day = reference_day or (max(dates) if dates else date(2026, 12, 6))

    # Identify items that act as secondary coverage of a primary paper (source_link)
    secondary_coverage_ids = {
        e["source"] for e in edges if e.get("kind") == "source_link"
    }

    scored: list[dict[str, Any]] = []
    for item in items:
        item_id = item["id"]
        full_text = " ".join(
            [item.get("title") or "", *(s.get("heading", "") + " " + s.get("body", "") for s in item.get("sections") or [])]
        )
        item_tokens = set(tokens(full_text))

        # 1. Source independence I(x)
        independence = PRIMARY_KIND_WEIGHT.get(item.get("kind", "original"), 0.75)
        if item_id in secondary_coverage_ids:
            # Coverage linking a primary paper shares the same underlying cluster
            independence = round(independence * 0.80, 3)

        # 2. Watched library & active focus relevance R(x, Q)
        if focus_terms:
            overlap = len(item_tokens.intersection(focus_terms))
            relevance = min(1.0, 0.35 + overlap / max(4.0, min(14.0, len(focus_terms))))
        else:
            relevance = 0.55
        if item_id in saved_ids:
            relevance = min(1.0, relevance + 0.25)
        if item_id in bookmarked_ids or item_id in noted_ids:
            relevance = min(1.0, relevance + 0.15)
        relevance = round(relevance, 3)

        # 3. Discrepancy / qualifier / counter-evidence signal dH(x)
        discrepancy_hits = len(DISCREPANCY_RE.findall(full_text))
        discrepancy = round(min(1.0, discrepancy_hits / 6.0), 3)

        # 4. Cross-domain graph bridging potential C(x)
        incident = [e for e in edges if e.get("source") == item_id or e.get("target") == item_id]
        neighbor_publishers: set[str] = set()
        non_publish_kinds: set[str] = set()
        for e in incident:
            other_id = e["target"] if e["source"] == item_id else e["source"]
            if e.get("kind") != "published":
                non_publish_kinds.add(str(e.get("kind")))
            if other_id in by_id:
                neighbor_publishers.add(by_id[other_id].get("publisher", ""))
        bridge = round(
            min(1.0, 0.20 + 0.28 * len(non_publish_kinds) + 0.24 * len(neighbor_publishers)),
            3,
        )

        # 5. Time decay & inspection cost penalty (-lambda * Cost)
        pub_day = _parse_day(item.get("publishedAt"))
        age_days = max(0, (ref_day - pub_day).days) if pub_day else 30
        age_penalty = min(0.35, 0.35 * (1.0 - math.exp(-age_days / 60.0)))
        length_penalty = min(0.15, len(full_text) / 40_000.0)
        decay_cost = round(age_penalty + length_penalty, 3)

        # A fixed-weight sigmoid ranks candidates. The API field is named probability.
        linear = (
            1.45 * independence
            + 1.35 * relevance
            + 1.15 * discrepancy
            + 1.25 * bridge
            - 1.60 * decay_cost
            - 2.25
        )
        probability = round(_sigmoid(linear), 3)

        # Active saved/noted items stay Hot; otherwise map via thresholds
        active_pinned = item_id in saved_ids or item_id in noted_ids or item_id in bookmarked_ids
        if active_pinned or probability >= HOT_THRESHOLD:
            tier = "hot"
        elif probability >= COLD_THRESHOLD:
            tier = "warm"
        else:
            tier = "cold"

        reheat_candidate = (tier in {"warm", "cold"}) and (bridge >= 0.48 or discrepancy >= 0.5)

        scored.append({
            "itemId": item_id,
            "versionId": item["versionId"],
            "title": item["title"],
            "publisher": item["publisher"],
            "kind": item["kind"],
            "probability": probability,
            "tier": tier,
            "reheatCandidate": reheat_candidate,
            "dimensions": {
                "independence": independence,
                "relevance": relevance,
                "discrepancy": discrepancy,
                "bridge": bridge,
                "decayCost": decay_cost,
            },
            "summary": (
                f"P={probability:.2f} · {tier.upper()}（一手权重 {independence:.2f} / 关注匹配 {relevance:.2f} / "
                f"边界分歧 {discrepancy:.2f} / 图谱桥接 {bridge:.2f} / 衰减代价 -{decay_cost:.2f}）"
            ),
        })

    scored.sort(key=lambda row: (-row["probability"], row["title"]))
    counts = {
        "hot": sum(1 for r in scored if r["tier"] == "hot"),
        "warm": sum(1 for r in scored if r["tier"] == "warm"),
        "cold": sum(1 for r in scored if r["tier"] == "cold"),
    }
    return {
        "referenceDay": ref_day.isoformat(),
        "thresholds": {"hot": HOT_THRESHOLD, "cold": COLD_THRESHOLD},
        "counts": counts,
        "items": scored,
    }
