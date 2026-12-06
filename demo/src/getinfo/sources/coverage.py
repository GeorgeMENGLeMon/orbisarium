from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone

from getinfo.sources.models import (
    Channel,
    CoverageGap,
    CoverageReport,
    Source,
)
from getinfo.utils import utc_now


ACTIVE_STATUSES = {
    "high_trust_active",
    "specialist_active",
}
CANONICAL_CHANNEL_TYPES = {
    "homepage",
    "official_homepage",
    "institutional_profile",
    "canonical_owner_page",
}


def _aware_datetime(value: object) -> datetime:
    parsed = datetime.fromisoformat(str(value))
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed


def build_coverage_report(
    sources: list[Source],
    channels: list[Channel],
    *,
    stale_source_ids: tuple[str, ...] = (),
    stale_after_intervals: int = 2,
) -> CoverageReport:
    dimensions: dict[str, dict[str, int]] = {}

    def add_dimension(name: str, values: list[str]) -> None:
        dimensions[name] = dict(sorted(Counter(values).items()))

    add_dimension("source_type", [source.source_type for source in sources])
    add_dimension("lifecycle_status", [source.lifecycle_status for source in sources])
    add_dimension("privacy_scope", [source.privacy_scope for source in sources])
    add_dimension(
        "source_family",
        [
            str(source.raw.get("candidate_raw", {}).get("source_family") or "unknown")
            for source in sources
        ],
    )
    add_dimension(
        "domain",
        [
            str(source.raw.get("candidate_raw", {}).get("domain") or "unknown")
            for source in sources
        ],
    )
    add_dimension(
        "parent_entity",
        [source.parent_entity_id or "unlinked" for source in sources],
    )
    add_dimension(
        "language",
        [
            str(source.raw.get("candidate_raw", {}).get("language") or "unknown")
            for source in sources
        ],
    )
    add_dimension(
        "geography",
        [
            str(source.raw.get("candidate_raw", {}).get("geography") or "unknown")
            for source in sources
        ],
    )
    add_dimension("channel_type", [channel.channel_type for channel in channels])

    now = datetime.now(timezone.utc)
    historical_depth: list[str] = []
    freshness: list[str] = []
    derived_stale_ids = set(stale_source_ids)
    for source in sources:
        first_capture = source.raw.get("first_capture_at")
        last_success = source.raw.get("last_successful_capture_at")
        if first_capture:
            try:
                days = max(
                    0,
                    (now - _aware_datetime(first_capture)).days,
                )
            except ValueError:
                days = 0
            historical_depth.append(
                "365d_plus"
                if days >= 365
                else "90d_365d"
                if days >= 90
                else "30d_90d"
                if days >= 30
                else "under_30d"
            )
        else:
            historical_depth.append("none")
        if last_success:
            try:
                age_minutes = max(
                    0,
                    int(
                        (
                            now - _aware_datetime(last_success)
                        ).total_seconds()
                        // 60
                    ),
                )
            except ValueError:
                age_minutes = 10**9
            interval = int(
                source.raw.get("refresh_policy", {}).get("interval_minutes")
                or 24 * 60
            )
            stale = age_minutes > interval * stale_after_intervals
            freshness.append("stale" if stale else "fresh")
            if stale:
                derived_stale_ids.add(source.id)
        else:
            freshness.append("never_captured")
            derived_stale_ids.add(source.id)
    add_dimension("historical_depth", historical_depth)
    add_dimension("capture_freshness", freshness)

    channels_by_entity: dict[str, set[str]] = {}
    for source in sources:
        if source.parent_entity_id:
            channels_by_entity.setdefault(source.parent_entity_id, set())
    source_by_id = {source.id: source for source in sources}
    for channel in channels:
        source = source_by_id.get(channel.source_id)
        if source is not None and source.parent_entity_id:
            channels_by_entity.setdefault(source.parent_entity_id, set()).add(
                channel.channel_type
            )

    gaps: list[CoverageGap] = []
    for entity_id, channel_types in sorted(channels_by_entity.items()):
        if channel_types.isdisjoint(CANONICAL_CHANNEL_TYPES):
            gaps.append(
                CoverageGap(
                    dimension="entity_channel",
                    key=entity_id,
                    reason="missing_canonical_channel",
                    priority="p0",
                )
            )
    for source in sources:
        if source.lifecycle_status in {
            "candidate",
            "probation",
            "canonical_verified",
        }:
            gaps.append(
                CoverageGap(
                    dimension="source_lifecycle",
                    key=source.id,
                    reason="source_not_yet_active",
                    priority=str(
                        source.raw.get("candidate_raw", {}).get("priority") or "p1"
                    ),
                )
            )
    return CoverageReport(
        generated_at=utc_now(),
        source_count=len(sources),
        active_count=sum(source.lifecycle_status in ACTIVE_STATUSES for source in sources),
        dimensions=dimensions,
        gaps=tuple(gaps),
        stale_source_ids=tuple(sorted(derived_stale_ids)),
    )
