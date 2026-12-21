"""Collector V2 orchestration service: bounded manual refresh + Step 1 track metadata."""
from __future__ import annotations

import json
import re
from typing import Any
from uuid import uuid4

from getinfo.collector_v2.adapters import CollectedEntry, HttpFetcher, default_http_fetch
from getinfo.collector_v2.adapters.arxiv import parse_arxiv_feed
from getinfo.collector_v2.adapters.github_releases import parse_github_releases
from getinfo.collector_v2.adapters.openalex import parse_openalex_works
from getinfo.collector_v2.adapters.rss_atom import parse_rss_or_atom
from getinfo.collector_v2.store import CollectorV2Store
from getinfo.utils import utc_now

REFRESHABLE_KINDS = frozenset({"rss", "atom", "arxiv", "github_release", "openalex"})

COURSE_RE = re.compile(
    r"\b(?:course|lecture|tutorial|curriculum|syllabus|textbook|guide|walkthrough|cs\d{3}|mit\s*6\.)\b|教程|课程|讲义|入门指南",
    re.IGNORECASE,
)
COUNTEREXAMPLE_RE = re.compile(
    r"\b(?:limitation|counterexample|however|fails?\s+to|trade-off|ablation|critique|rebuttal|not\s+reproducible)\b|反例|局限|分歧|无法复现|边界",
    re.IGNORECASE,
)


def classify_stream_track(doc: dict[str, Any], *, is_followed_source: bool = False) -> tuple[str, dict[str, float]]:
    """Deterministic Step 1 4-track routing preview (Kernel V2 PPR lands in Step 2)."""
    text = f"{doc.get('title', '')}\n{doc.get('body', '')[:1200]}"
    has_course = bool(COURSE_RE.search(text))
    has_counter = bool(COUNTEREXAMPLE_RE.search(text))
    source_kind = doc.get("sourceKind") or ""
    version_num = int(doc.get("versionNum") or 1)

    trust_rank = 0.85 if is_followed_source else (0.55 if source_kind in {"arxiv", "github_release", "openalex"} else 0.40)
    indep_sources = 0.75 if version_num > 1 or source_kind in {"arxiv", "openalex"} else 0.50
    discrepancy = 0.80 if has_counter else 0.25
    age_decay = 0.08 if has_course else 0.35

    if has_course:
        track = "learning_course"
    elif has_counter:
        track = "exploration_counterexample"
    elif is_followed_source or source_kind in {"github_release", "clip"}:
        track = "trusted_primary"
    else:
        track = "breaking_cross_source"

    return track, {
        "trustRank": round(trust_rank, 3),
        "indepSources": round(indep_sources, 3),
        "discrepancy": round(discrepancy, 3),
        "ageDecay": round(age_decay, 3),
    }


def _parse_for_kind(
    channel_kind: str,
    payload: bytes,
    *,
    seed_entity_id: str | None,
    max_items: int,
) -> list[CollectedEntry]:
    if channel_kind in {"rss", "atom"}:
        return parse_rss_or_atom(payload, max_items=max_items, default_kind=channel_kind)
    if channel_kind == "arxiv":
        return parse_arxiv_feed(payload, max_items=max_items)
    if channel_kind == "github_release":
        return parse_github_releases(payload, max_items=max_items)
    if channel_kind == "openalex":
        return parse_openalex_works(payload, seed_entity_id=seed_entity_id, max_items=max_items)
    return []


class CollectorV2Service:
    def __init__(
        self,
        store: CollectorV2Store,
        *,
        fetcher: HttpFetcher | None = None,
    ):
        self.store = store
        self.fetcher: HttpFetcher = fetcher or default_http_fetch

    def refresh_channels(
        self,
        *,
        channel_ids: list[str] | None = None,
        kinds: list[str] | None = None,
        max_per_channel: int = 5,
    ) -> dict[str, Any]:
        """Manually refresh selected public channels (serial, bounded, zero timers, polite conditional GET)."""
        all_channels = self.store.list_channels()
        if channel_ids:
            wanted = set(channel_ids)
            targets = [c for c in all_channels if c["id"] in wanted]
        elif kinds:
            wanted_kinds = set(kinds)
            targets = [c for c in all_channels if c["channelKind"] in wanted_kinds]
        else:
            targets = [c for c in all_channels if c["channelKind"] in REFRESHABLE_KINDS]

        run_id = f"ref_{uuid4().hex[:12]}"
        checked_at = utc_now()
        new_docs = 0
        skipped_unchanged = 0
        proposals_created = 0
        updated_versions: list[dict[str, Any]] = []
        channel_results: list[dict[str, Any]] = []

        for ch in targets:
            cid = ch["id"]
            ckind = ch["channelKind"]
            if ckind not in REFRESHABLE_KINDS:
                channel_results.append({
                    "channelId": cid,
                    "channelKind": ckind,
                    "status": "skipped",
                    "channelStatus": ch["channelStatus"],
                    "fetched": 0,
                    "revised": 0,
                    "unchanged": 0,
                    "proposalsCreated": 0,
                    "error": f"Channel kind '{ckind}' is manual-only / non-fetchable.",
                })
                continue

            req_headers: dict[str, str] = {}
            if ch.get("etag"):
                req_headers["If-None-Match"] = ch["etag"]
            if ch.get("lastModified"):
                req_headers["If-Modified-Since"] = ch["lastModified"]
            if ckind == "github_release":
                req_headers["Accept"] = "application/atom+xml, application/vnd.github+json"
            elif ckind == "openalex":
                req_headers["Accept"] = "application/json"

            try:
                resp = self.fetcher(ch["url"], req_headers)
            except Exception as exc:
                self.store.update_channel_receipt(
                    cid,
                    channel_status=ch["channelStatus"],
                    last_error=str(exc)[:300],
                )
                channel_results.append({
                    "channelId": cid,
                    "channelKind": ckind,
                    "status": "error",
                    "channelStatus": ch["channelStatus"],
                    "fetched": 0,
                    "revised": 0,
                    "unchanged": 0,
                    "proposalsCreated": 0,
                    "error": str(exc)[:300],
                })
                continue

            if resp.status == 304:
                self.store.update_channel_receipt(
                    cid,
                    channel_status="verified",
                    capture_mode="api_verified" if ckind in {"openalex", "github_release"} else "rss_verified",
                    last_error=None,
                )
                channel_results.append({
                    "channelId": cid,
                    "channelKind": ckind,
                    "status": "not_modified",
                    "channelStatus": "verified",
                    "fetched": 0,
                    "revised": 0,
                    "unchanged": 0,
                    "proposalsCreated": 0,
                    "error": None,
                })
                continue

            if resp.status in {403, 429}:
                err_msg = f"HTTP {resp.status} (rate-limited or access blocked; no anti-bot bypass attempted)"
                self.store.update_channel_receipt(
                    cid,
                    channel_status="blocked",
                    capture_mode="rate_limited",
                    last_error=err_msg,
                )
                channel_results.append({
                    "channelId": cid,
                    "channelKind": ckind,
                    "status": "rate_limited" if resp.status == 429 else "blocked",
                    "channelStatus": "blocked",
                    "fetched": 0,
                    "revised": 0,
                    "unchanged": 0,
                    "proposalsCreated": 0,
                    "error": err_msg,
                })
                continue

            if resp.status < 200 or resp.status >= 300:
                err_msg = f"HTTP {resp.status}"
                self.store.update_channel_receipt(cid, channel_status=ch["channelStatus"], last_error=err_msg)
                channel_results.append({
                    "channelId": cid,
                    "channelKind": ckind,
                    "status": "error",
                    "channelStatus": ch["channelStatus"],
                    "fetched": 0,
                    "revised": 0,
                    "unchanged": 0,
                    "proposalsCreated": 0,
                    "error": err_msg,
                })
                continue

            try:
                entries = _parse_for_kind(
                    ckind,
                    resp.body,
                    seed_entity_id=ch["entityId"],
                    max_items=max_per_channel,
                )
            except Exception as exc:
                err_msg = f"Parse error: {exc}"
                self.store.update_channel_receipt(cid, channel_status=ch["channelStatus"], last_error=err_msg[:300])
                channel_results.append({
                    "channelId": cid,
                    "channelKind": ckind,
                    "status": "error",
                    "channelStatus": ch["channelStatus"],
                    "fetched": 0,
                    "revised": 0,
                    "unchanged": 0,
                    "proposalsCreated": 0,
                    "error": err_msg[:300],
                })
                continue

            ch_new = 0
            ch_rev = 0
            ch_unchanged = 0
            ch_props = 0

            for entry in entries:
                outcome = self.store.upsert_document_version(
                    url=entry.url,
                    title=entry.title,
                    body=entry.body,
                    source_kind=entry.source_kind,
                    privacy_scope="public",
                    author=entry.author,
                    published_at=entry.published_at,
                    publisher_entity_id=ch["entityId"],
                    channel_id=cid,
                    raw_payload=entry.raw_payload,
                    raw_ext=entry.raw_ext,
                    metadata=entry.metadata,
                )
                if outcome["status"] == "created":
                    ch_new += 1
                    new_docs += 1
                elif outcome["status"] == "revised":
                    ch_rev += 1
                    updated_versions.append({
                        "documentId": outcome["documentId"],
                        "canonicalUrl": outcome["canonicalUrl"],
                        "title": entry.title,
                        "fromVersion": outcome["versionNum"] - 1,
                        "toVersion": outcome["versionNum"],
                        "versionId": outcome["versionId"],
                        "diffSummary": outcome["diffSummary"] or "内容更新",
                    })
                else:
                    ch_unchanged += 1
                    skipped_unchanged += 1

                # Record Step 1 deterministic feature snapshot for created/revised docs
                if outcome["status"] in {"created", "revised"}:
                    track, feats = classify_stream_track(
                        {"title": entry.title, "body": entry.body, "sourceKind": entry.source_kind, "versionNum": outcome["versionNum"]},
                        is_followed_source=(ch["channelStatus"] == "verified"),
                    )
                    score = round(
                        0.35 * feats["trustRank"]
                        + 0.30 * feats["indepSources"]
                        + 0.25 * feats["discrepancy"]
                        + 0.10 * (1.0 - feats["ageDecay"]),
                        3,
                    )
                    tier = "hot" if score >= 0.65 else ("warm" if score >= 0.45 else "cold")
                    with self.store.connection() as conn:
                        conn.execute(
                            """
                            INSERT INTO feature_snapshots(
                              id, document_id, version_id, track, features_json, final_score, tier, score_version, computed_at
                            ) VALUES(?,?,?,?,?,?,?,?,?)
                            """,
                            (
                                f"snap_{uuid4().hex[:14]}",
                                outcome["documentId"],
                                outcome["versionId"],
                                track,
                                json.dumps(feats, sort_keys=True),
                                score,
                                tier,
                                "kernel_v2_step1_heuristic",
                                utc_now(),
                            ),
                        )

                # Ingest candidate entities & co-author edges from OpenAlex as PENDING proposals (never auto-followed!)
                for cand in entry.candidate_entities:
                    self.store.upsert_entity(
                        entity_id=cand["entityId"],
                        entity_type=cand.get("entityType", "person"),
                        canonical_name=cand["canonicalName"],
                        external_ids=cand.get("externalIds"),
                        follow_state="candidate",
                    )
                for edge in entry.candidate_edges:
                    self.store.upsert_edge(
                        source_entity_id=edge["sourceEntityId"],
                        target_entity_id=edge["targetEntityId"],
                        edge_type=edge["edgeType"],
                        status="candidate",
                        is_collaboration=bool(edge.get("isCollaboration", False)),
                        evidence_url=edge.get("evidenceUrl"),
                        evidence_version_id=outcome["versionId"],
                        note=edge.get("note"),
                    )
                    self.store.create_proposal(
                        proposal_type="edge_candidate",
                        payload={
                            "sourceEntityId": edge["sourceEntityId"],
                            "targetEntityId": edge["targetEntityId"],
                            "edgeType": edge["edgeType"],
                            "evidenceUrl": edge.get("evidenceUrl"),
                            "reason": edge.get("note"),
                        },
                    )
                    ch_props += 1
                    proposals_created += 1

            self.store.update_channel_receipt(
                cid,
                channel_status="verified",
                capture_mode="api_verified" if ckind in {"openalex", "github_release"} else "rss_verified",
                etag=resp.headers.get("etag"),
                last_modified=resp.headers.get("last-modified"),
                last_error=None,
            )
            channel_results.append({
                "channelId": cid,
                "channelKind": ckind,
                "status": "ok",
                "channelStatus": "verified",
                "fetched": ch_new,
                "revised": ch_rev,
                "unchanged": ch_unchanged,
                "proposalsCreated": ch_props,
                "error": None,
            })

        return {
            "runId": run_id,
            "checkedAt": checked_at,
            "newDocuments": new_docs,
            "updatedVersions": updated_versions,
            "skippedUnchanged": skipped_unchanged,
            "proposalsCreated": proposals_created,
            "channelResults": channel_results,
        }

    def list_documents_with_meta(self, *, query: str | None = None, include_private: bool = True, limit: int = 100) -> dict[str, Any]:
        if query and query.strip():
            hits = self.store.search_fts(query, include_private=include_private, limit=limit)
            return {"query": query.strip(), "mode": "fts5", "total": len(hits), "matches": hits}

        docs = self.store.list_documents(limit=limit)
        if not include_private:
            docs = [d for d in docs if d["privacyScope"] == "public"]
        enriched = []
        for doc in docs:
            track, feats = classify_stream_track(doc, is_followed_source=(doc["channelStatus"] == "verified"))
            enriched.append({
                **doc,
                "track": track,
                "featureSummary": feats,
            })
        return {"query": "", "mode": "list", "total": len(enriched), "documents": enriched}
