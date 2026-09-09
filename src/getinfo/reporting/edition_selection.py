from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
from typing import Literal, Sequence


EditionRole = Literal["headline", "dossier", "archive", "rejected"]


@dataclass(frozen=True)
class EditionCandidate:
    record_id: str
    record_key: str
    title: str
    source_url: str
    source_id: str
    route: str
    topic_id: str
    org_id: str
    published_at: str
    fact_status: str
    privacy_scope: str
    capture_success: bool
    content_complete: bool
    grounded: bool
    index_like: bool
    headline_eligible: bool
    fresh_for_headline: bool
    deep_analysis_ready: bool
    renderable: bool
    evidence_ids: tuple[str, ...]
    evidence_quality: float
    importance: float
    novelty: float
    personal_fit: float
    convergence: float
    actionability: float
    freshness: float

    @property
    def editorial_score(self) -> float:
        components = (
            (self.evidence_quality, 0.15),
            (self.importance, 0.35),
            (self.novelty, 0.15),
            (self.personal_fit, 0.10),
            (self.convergence, 0.05),
            (self.actionability, 0.10),
            (self.freshness, 0.10),
        )
        return round(
            sum(max(0.0, min(1.0, value)) * weight for value, weight in components),
            6,
        )


@dataclass(frozen=True)
class EditionItem:
    record_id: str
    record_key: str
    source_id: str
    topic_id: str
    role: EditionRole
    reason: str
    display_rank: int | None
    editorial_score: float
    evidence_ids: tuple[str, ...]


@dataclass(frozen=True)
class DailyEditionManifest:
    status: str
    items: tuple[EditionItem, ...]
    coverage: dict[str, int]

    def _ids_for(self, role: EditionRole) -> tuple[str, ...]:
        return tuple(
            item.record_id
            for item in sorted(
                (candidate for candidate in self.items if candidate.role == role),
                key=lambda candidate: (
                    candidate.display_rank is None,
                    candidate.display_rank or 10**9,
                    candidate.record_id,
                ),
            )
        )

    @property
    def headline_ids(self) -> tuple[str, ...]:
        return self._ids_for("headline")

    @property
    def dossier_ids(self) -> tuple[str, ...]:
        return self._ids_for("dossier")

    @property
    def dossier_topic_ids(self) -> tuple[str, ...]:
        return tuple(
            item.topic_id
            for item in sorted(
                (candidate for candidate in self.items if candidate.role == "dossier"),
                key=lambda candidate: (
                    candidate.display_rank is None,
                    candidate.display_rank or 10**9,
                    candidate.record_id,
                ),
            )
        )

    @property
    def archive_ids(self) -> tuple[str, ...]:
        return self._ids_for("archive")

    @property
    def rejected_ids(self) -> tuple[str, ...]:
        return self._ids_for("rejected")

    @property
    def headline_desk_ids(self) -> tuple[str, ...]:
        return tuple(
            item.record_id
            for item in sorted(
                (
                    candidate
                    for candidate in self.items
                    if candidate.role in {"headline", "dossier"}
                ),
                key=lambda candidate: (
                    candidate.display_rank is None,
                    candidate.display_rank or 10**9,
                    candidate.record_id,
                ),
            )
        )


def _canonical_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def daily_edition_manifest_payload(manifest: DailyEditionManifest) -> dict[str, object]:
    return {
        "status": manifest.status,
        "coverage": manifest.coverage,
        "headline_desk_ids": list(manifest.headline_desk_ids),
        "headline_ids": list(manifest.headline_ids),
        "dossier_ids": list(manifest.dossier_ids),
        "dossier_topic_ids": list(manifest.dossier_topic_ids),
        "archive_ids": list(manifest.archive_ids),
        "rejected_ids": list(manifest.rejected_ids),
        "items": [asdict(item) for item in manifest.items],
    }


def daily_edition_content_id(
    *,
    run_id: str,
    product_id: str,
    manifest: DailyEditionManifest,
    dossier_topic_mapping: Sequence[dict[str, str]] | None = None,
) -> str:
    """Return an immutable edition identity for one exact editorial manifest."""

    manifest_json = _canonical_json(daily_edition_manifest_payload(manifest))
    identity_payload = _canonical_json(
        {
            "run_id": run_id,
            "product_id": product_id,
            "manifest_sha256": hashlib.sha256(manifest_json.encode("utf-8")).hexdigest(),
            "dossier_topic_mapping": list(dossier_topic_mapping or ()),
        }
    )
    return "daily_edition_" + hashlib.sha256(identity_payload.encode("utf-8")).hexdigest()[:20]


def persist_daily_edition(
    connection,
    *,
    edition_id: str,
    run_id: str,
    edition_date: str,
    product_id: str,
    manifest: DailyEditionManifest,
    candidates: dict[str, EditionCandidate],
    created_at: str,
) -> dict[str, object]:
    missing = {item.record_id for item in manifest.items} - set(candidates)
    if missing:
        raise ValueError(f"edition candidates missing records: {sorted(missing)}")
    manifest_payload = daily_edition_manifest_payload(manifest)
    manifest_json = _canonical_json(manifest_payload)
    manifest_sha256 = hashlib.sha256(manifest_json.encode("utf-8")).hexdigest()
    existing = connection.execute(
        "SELECT manifest_sha256 FROM daily_editions WHERE id = ?",
        (edition_id,),
    ).fetchone()
    if existing is not None:
        if str(existing[0]) != manifest_sha256:
            raise RuntimeError(f"daily edition {edition_id} already exists with different content")
        count = connection.execute(
            "SELECT COUNT(*) FROM daily_edition_items WHERE edition_id = ?",
            (edition_id,),
        ).fetchone()[0]
        return {
            "edition_id": edition_id,
            "manifest_sha256": manifest_sha256,
            "item_count": int(count),
            "idempotent": True,
        }

    connection.execute(
        """
        INSERT INTO daily_editions (
          id, run_id, edition_date, product_id, status,
          headline_count, dossier_count, archive_count, rejected_count,
          coverage_json, manifest_sha256, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            edition_id,
            run_id,
            edition_date,
            product_id,
            manifest.status,
            len(manifest.headline_desk_ids),
            len(manifest.dossier_ids),
            len(manifest.archive_ids),
            len(manifest.rejected_ids),
            _canonical_json(manifest.coverage),
            manifest_sha256,
            created_at,
        ),
    )
    for item in manifest.items:
        candidate = candidates[item.record_id]
        item_payload = {
            **asdict(candidate),
            "role": item.role,
            "reason": item.reason,
            "display_rank": item.display_rank,
            "editorial_score": item.editorial_score,
        }
        connection.execute(
            """
            INSERT INTO daily_edition_items (
              edition_id, normalized_event_id, record_key, primary_role,
              display_rank, route, source_id, reason, editorial_score,
              evidence_ids_json, item_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                edition_id,
                item.record_id,
                item.record_key,
                item.role,
                item.display_rank,
                candidate.route,
                candidate.source_id,
                item.reason,
                item.editorial_score,
                _canonical_json(list(item.evidence_ids)),
                _canonical_json(item_payload),
                created_at,
            ),
        )
    return {
        "edition_id": edition_id,
        "manifest_sha256": manifest_sha256,
        "item_count": len(manifest.items),
        "idempotent": False,
    }


def _rejection_reason(candidate: EditionCandidate) -> str | None:
    if not candidate.capture_success:
        return "capture_failed"
    if not candidate.source_url or not candidate.grounded or not candidate.evidence_ids:
        return "missing_grounded_evidence"
    if candidate.index_like:
        return "index_or_homepage_snapshot"
    if not candidate.headline_eligible:
        return "not_a_concrete_event"
    if not candidate.fresh_for_headline:
        return "outside_daily_freshness_window"
    if not candidate.content_complete:
        return "incomplete_source_content"
    return None


def select_daily_edition(
    candidates: Sequence[EditionCandidate],
    *,
    headline_min: int = 15,
    headline_max: int = 20,
    dossier_min: int = 3,
    dossier_max: int = 5,
    max_per_source: int = 3,
    max_per_org: int = 4,
    max_per_topic: int = 6,
    required_dossier_topic_ids: Sequence[str] | None = None,
) -> DailyEditionManifest:
    """Assign every candidate to one explicit editorial role.

    A dossier is part of the visible headline desk but receives the deeper research
    treatment. Valid records omitted from the desk remain queryable in the archive.
    """

    ordered = sorted(
        candidates,
        key=lambda candidate: (
            -candidate.editorial_score,
            candidate.published_at,
            candidate.record_id,
        ),
    )
    roles: dict[str, EditionItem] = {}
    eligible: list[EditionCandidate] = []
    seen_record_keys: set[str] = set()

    for candidate in ordered:
        rejection = _rejection_reason(candidate)
        if rejection is not None:
            roles[candidate.record_id] = EditionItem(
                record_id=candidate.record_id,
                record_key=candidate.record_key,
                source_id=candidate.source_id,
                topic_id=candidate.topic_id,
                role="rejected",
                reason=rejection,
                display_rank=None,
                editorial_score=candidate.editorial_score,
                evidence_ids=candidate.evidence_ids,
            )
            continue
        if candidate.record_key in seen_record_keys:
            roles[candidate.record_id] = EditionItem(
                record_id=candidate.record_id,
                record_key=candidate.record_key,
                source_id=candidate.source_id,
                topic_id=candidate.topic_id,
                role="archive",
                reason="duplicate_record_version",
                display_rank=None,
                editorial_score=candidate.editorial_score,
                evidence_ids=candidate.evidence_ids,
            )
            continue
        seen_record_keys.add(candidate.record_key)
        eligible.append(candidate)

    requested_dossier_topics = tuple(
        str(topic_id).strip()
        for topic_id in (required_dossier_topic_ids or ())
        if str(topic_id).strip()
    )
    required_dossier_topics = tuple(dict.fromkeys(requested_dossier_topics))
    required_dossier_candidates: list[EditionCandidate] = []
    for topic_id in required_dossier_topics:
        candidate = next(
            (
                item
                for item in eligible
                if item.topic_id == topic_id
                and item.deep_analysis_ready
                and item.renderable
            ),
            None,
        )
        if candidate is not None:
            required_dossier_candidates.append(candidate)

    source_counts: dict[str, int] = {}
    org_counts: dict[str, int] = {}
    topic_counts: dict[str, int] = {}
    selected: list[EditionCandidate] = list(required_dossier_candidates)
    selected_ids = {candidate.record_id for candidate in selected}
    for candidate in selected:
        source_counts[candidate.source_id] = source_counts.get(candidate.source_id, 0) + 1
        if candidate.org_id:
            org_counts[candidate.org_id] = org_counts.get(candidate.org_id, 0) + 1
        if candidate.topic_id:
            topic_counts[candidate.topic_id] = topic_counts.get(candidate.topic_id, 0) + 1
    for candidate in eligible:
        if len(selected) >= headline_max:
            break
        if candidate.record_id in selected_ids:
            continue
        if source_counts.get(candidate.source_id, 0) >= max_per_source:
            continue
        if candidate.org_id and org_counts.get(candidate.org_id, 0) >= max_per_org:
            continue
        if candidate.topic_id and topic_counts.get(candidate.topic_id, 0) >= max_per_topic:
            continue
        selected.append(candidate)
        selected_ids.add(candidate.record_id)
        source_counts[candidate.source_id] = source_counts.get(candidate.source_id, 0) + 1
        if candidate.org_id:
            org_counts[candidate.org_id] = org_counts.get(candidate.org_id, 0) + 1
        if candidate.topic_id:
            topic_counts[candidate.topic_id] = topic_counts.get(candidate.topic_id, 0) + 1

    order_by_record_id = {
        candidate.record_id: index for index, candidate in enumerate(ordered)
    }
    selected.sort(key=lambda candidate: order_by_record_id[candidate.record_id])
    if required_dossier_topic_ids is not None:
        required_record_ids = {
            candidate.record_id for candidate in required_dossier_candidates
        }
        dossier_candidates = [
            candidate
            for candidate in selected
            if candidate.record_id in required_record_ids
        ][:dossier_max]
    else:
        dossier_candidates = [
            candidate
            for candidate in selected
            if candidate.deep_analysis_ready and candidate.renderable
        ][:dossier_max]
    dossier_ids = {candidate.record_id for candidate in dossier_candidates}

    for display_rank, candidate in enumerate(selected, start=1):
        is_dossier = candidate.record_id in dossier_ids
        roles[candidate.record_id] = EditionItem(
            record_id=candidate.record_id,
            record_key=candidate.record_key,
            source_id=candidate.source_id,
            topic_id=candidate.topic_id,
            role="dossier" if is_dossier else "headline",
            reason="deep_research_ready" if is_dossier else "headline_selected",
            display_rank=display_rank,
            editorial_score=candidate.editorial_score,
            evidence_ids=candidate.evidence_ids,
        )

    for candidate in eligible:
        if candidate.record_id in selected_ids:
            continue
        roles[candidate.record_id] = EditionItem(
            record_id=candidate.record_id,
            record_key=candidate.record_key,
            source_id=candidate.source_id,
            topic_id=candidate.topic_id,
            role="archive",
            reason="valid_but_outside_daily_budget",
            display_rank=None,
            editorial_score=candidate.editorial_score,
            evidence_ids=candidate.evidence_ids,
        )

    headline_count = len(selected)
    dossier_count = len(dossier_candidates)
    dossier_topic_ids = tuple(candidate.topic_id for candidate in dossier_candidates)
    headline_deficit = max(0, headline_min - headline_count)
    dossier_deficit = max(0, dossier_min - dossier_count)
    dossier_binding_exact = (
        required_dossier_topic_ids is None
        or (
            dossier_min == dossier_max == len(requested_dossier_topics)
            and len(required_dossier_topics) == len(requested_dossier_topics)
            and set(dossier_topic_ids) == set(required_dossier_topics)
            and len(dossier_topic_ids) == len(required_dossier_topics)
        )
    )
    if not dossier_binding_exact and headline_deficit:
        status = "degraded_coverage_and_dossier_binding"
    elif not dossier_binding_exact:
        status = "degraded_dossier_binding"
    elif headline_deficit and dossier_deficit:
        status = "degraded_coverage_and_research_depth"
    elif headline_deficit:
        status = "degraded_coverage"
    elif dossier_deficit:
        status = "degraded_research_depth"
    else:
        status = "ready"

    role_items = tuple(roles[candidate.record_id] for candidate in candidates)
    coverage = {
        "headline_target_min": headline_min,
        "headline_target_max": headline_max,
        "headline_count": headline_count,
        "headline_deficit": headline_deficit,
        "dossier_target_min": dossier_min,
        "dossier_target_max": dossier_max,
        "dossier_count": dossier_count,
        "dossier_deficit": dossier_deficit,
        "required_dossier_topic_count": len(requested_dossier_topics),
        "required_distinct_dossier_topic_count": len(required_dossier_topics),
        "matched_dossier_topic_count": len(set(dossier_topic_ids)),
        "dossier_binding_exact": int(dossier_binding_exact),
        "archive_count": sum(item.role == "archive" for item in role_items),
        "rejected_count": sum(item.role == "rejected" for item in role_items),
    }
    return DailyEditionManifest(status=status, items=role_items, coverage=coverage)
