from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from getinfo.sources.models import CaptureSchedule
from getinfo.utils import load_data


@dataclass(frozen=True)
class CapturePolicy:
    base_intervals: dict[str, int]
    manual_review_below: float = 0.35
    degrade_cadence_below: float = 0.5
    stale_after_intervals: int = 2
    profile_refresh_minutes: dict[str, int] | None = None
    private_runtime: str = "local_hybrid_only"
    auto_captcha: bool = False
    credential_export: bool = False

    def profile_refresh_interval(self, refresh_kind: str) -> int:
        intervals = self.profile_refresh_minutes or {}
        if refresh_kind not in intervals:
            raise KeyError(refresh_kind)
        return int(intervals[refresh_kind])

    def allows_runtime(self, *, privacy_scope: str, runtime_profile: str) -> bool:
        if privacy_scope == "public":
            return True
        if self.private_runtime != "local_hybrid_only":
            return True
        return runtime_profile in {
            "local_dev",
            "local_hybrid",
            "mac_private",
        }

    @classmethod
    def defaults(cls) -> "CapturePolicy":
        return cls(
            base_intervals={
                "official_research_blog": 60,
                "official_blog": 180,
                "official_changelog": 60,
                "paper_index": 240,
                "university_lab_news": 720,
                "x_account": 720,
                "zhihu_account": 1440,
                "community_forum": 360,
                "financial_specialist": 720,
                "company_filing": 180,
            },
            profile_refresh_minutes={
                "active_people_labs": 1440,
                "graph_expansion": 10080,
                "historical_reconciliation": 43200,
            },
        )

    @classmethod
    def from_path(cls, path: str | Path) -> "CapturePolicy":
        config = load_data(path)
        health = config.get("health", {})
        private = config.get("private_sources", {})
        profile_refresh = config.get("profile_refresh", {})
        return cls(
            base_intervals={
                str(key): int(value)
                for key, value in config.get("interval_minutes", {}).items()
            },
            manual_review_below=float(health.get("manual_review_below", 0.35)),
            degrade_cadence_below=float(
                health.get("degrade_cadence_below", 0.5)
            ),
            stale_after_intervals=int(health.get("stale_after_intervals", 2)),
            profile_refresh_minutes={
                str(key.removesuffix("_minutes")): int(value)
                for key, value in profile_refresh.items()
            },
            private_runtime=str(private.get("runtime") or "local_hybrid_only"),
            auto_captcha=bool(private.get("auto_captcha", False)),
            credential_export=bool(private.get("credential_export", False)),
        )

    def schedule(
        self,
        *,
        source_type: str,
        priority: str,
        capture_health: float,
        changed_recently: bool,
    ) -> CaptureSchedule:
        interval = self.base_intervals.get(source_type, 24 * 60)
        if priority == "p0":
            interval = max(15, interval // 2)
        if changed_recently:
            interval = max(15, interval // 2)
        manual_review = capture_health < self.manual_review_below
        if capture_health < self.degrade_cadence_below:
            interval = max(interval, 24 * 60)
        elif capture_health < 0.75:
            interval = int(interval * 1.5)
        return CaptureSchedule(
            interval_minutes=interval,
            jitter_minutes=max(2, min(30, interval // 10)),
            requires_manual_review=manual_review,
            reason=(
                "capture health requires manual diagnosis"
                if manual_review
                else "adaptive role, priority, freshness, and health policy"
            ),
        )
