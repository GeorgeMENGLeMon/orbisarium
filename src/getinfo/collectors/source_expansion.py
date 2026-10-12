"""Manual source expansion: bounded transport, existing versions, explained event projections."""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from getinfo.collectors.official_backfill import ArchiveRequests
from getinfo.collectors.source_expansion_adapters import parse_source
from getinfo.research_slice.demo import open_slice
from getinfo.research_slice.service import stable
from getinfo.source_documents.versioning import CapturedPage
from getinfo.sources.identity import canonicalize_url
from getinfo.utils import utc_now
from getinfo.workbench.network import FetchError, fetch


class _ReadOnlyReplay(ArchiveRequests):
    def checkpoint(self):
        # Replay operates on in-memory accounting without rewriting source receipts.
        pass


class BoundedRequests:
    def __init__(self, root, *, fetcher=fetch, max_requests=48, max_bytes=30_000_000,
                 min_interval=1.5, dns_mode="system", replay=False):
        self.root, self.fetcher = Path(root), fetcher
        self.max_requests, self.max_bytes, self.replay = max_requests, max_bytes, replay
        if min(max_requests, max_bytes) <= 0 or min_interval < 0:
            raise ValueError("Positive request/byte budgets required")
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root/"responses").mkdir(exist_ok=True)
        receipt_path = self.root/"receipt.json"
        if receipt_path.exists():
            self.receipt = json.loads(receipt_path.read_text())
            if self.receipt.get("kind") != "source-expansion-transport-v02":
                raise ValueError("Matching receipt required")
            for row in self.receipt["requests"].values():
                if row["status"] == "received":
                    path = (self.root/row["payload_path"]).resolve()
                    if not path.is_relative_to(self.root/"responses") or hashlib.sha256(path.read_bytes()).hexdigest() != row["sha256"]:
                        raise ValueError("Response path/checksum mismatch")
        elif replay:
            raise ValueError("Replay requires a saved receipt")
        else:
            self.receipt = {"kind": "source-expansion-transport-v02", "started_at": utc_now(), "requests": {},
                            "models_called": False, "credentials_used": False, "paid_api_calls": False}
        self.receipt["network_fetches_this_invocation"] = 0
        self.receipt.setdefault("network_requests_total", sum(
            not any(marker in row.get("error", "").lower() for marker in ("budget exhausted", "offline replay"))
            for row in self.receipt["requests"].values()))
        self.receipt.setdefault("received_bytes_total", sum(row.get("bytes", 0) for row in self.receipt["requests"].values()))
        self.receipt.setdefault("access_outcomes", {})
        self.bytes_received = 0
        self.robot_origins = {}
        adapter = _ReadOnlyReplay if replay else ArchiveRequests
        self.requests = adapter(self.root, self.receipt, self._fetch, min_interval=min_interval,
                                        dns_mode=dns_mode, denial_limit=1)

    def _fetch(self, url, **kwargs):
        if self.replay:
            self.receipt["network_fetches_this_invocation"] -= 1
            raise ValueError("Offline replay has no saved response; network disabled")
        if self.receipt["network_requests_total"] >= self.max_requests or self.receipt["received_bytes_total"] >= self.max_bytes:
            self.receipt["network_fetches_this_invocation"] -= 1
            raise ValueError("Collection request/byte budget exhausted")
        kwargs["max_bytes"] = min(kwargs["max_bytes"], self.max_bytes-self.receipt["received_bytes_total"])
        kwargs["redirect_policy"] = lambda destination: self._check_redirect(url, destination)
        self.receipt["network_requests_total"] += 1
        response = self.fetcher(url, **kwargs)
        self.bytes_received += len(response.payload)
        self.receipt["received_bytes_total"] += len(response.payload)
        if urlsplit(url).path == "/robots.txt" and (
            "html" in response.content_type.casefold() or response.payload.lstrip().lower().startswith((b"<!doctype", b"<html"))):
            raise ValueError("Robots endpoint returned a login/HTML shell, not a policy")
        return response

    def _check_redirect(self, original, destination):
        before, after = urlsplit(original), urlsplit(destination)
        if (before.scheme, before.netloc) != (after.scheme, after.netloc):
            raise ValueError("Cross-origin redirect requires a separately approved source/robots policy")
        if before.path != "/robots.txt":
            parser = self.requests.robots.get(before.hostname)
            if parser is None or not parser.can_fetch("GetInformation-Reader", destination):
                raise ValueError("Redirect destination excluded by robots policy")

    def get(self, url, *, max_bytes=5_000_000):
        host = (urlsplit(url).hostname or "").removeprefix("www.")
        outcome = self.receipt["access_outcomes"].get(url)
        if outcome and outcome["status"] == "failed":
            if outcome.get("error_type") == "FetchError":
                phase = outcome.get("phase", "previous_attempt")
                raise FetchError(phase, outcome["error"].removeprefix(phase+": "))
            error_type = PermissionError if outcome.get("error_type") == "PermissionError" else ValueError
            raise error_type(outcome["error"])
        try:
            if host in {"linkedin.com", "scholar.google.com", "x.com", "twitter.com"}:
                raise PermissionError("Profile is link-only; no authorized scraping configured")
            cached = self.receipt["requests"].get(url)
            if not cached and (self.receipt["network_requests_total"] >= self.max_requests or self.receipt["received_bytes_total"] >= self.max_bytes):
                raise ValueError("Collection request/byte budget exhausted")
            if not cached and self.replay:
                raise ValueError("Offline replay has no saved response; network disabled")
            parts = urlsplit(url)
            origin = (parts.scheme, parts.netloc)
            if self.robot_origins.get(parts.hostname) != origin:
                self.requests.robots.pop(parts.hostname, None)
                self.robot_origins[parts.hostname] = origin
            response = self.requests.request(url, max_bytes=max_bytes)
            self.receipt["access_outcomes"][url] = {"status": "received", "captured_at": self.captured_at(url)}
            self.requests.checkpoint()
            return response
        except Exception as error:
            saved = self.receipt["requests"].get(url, {})
            self.receipt["access_outcomes"][url] = {
                "status": "failed", "error": str(error), "error_type": type(error).__name__,
                "phase": getattr(error, "phase", "policy"),
                "captured_at": saved.get("captured_at") or self.receipt["started_at"]}
            self.requests.checkpoint()
            raise

    def captured_at(self, url):
        return self.receipt["requests"][url]["captured_at"]


class ExpansionArchive:
    def __init__(self, root, *, dataset, clock=utc_now):
        self.root, self.dataset, self.clock = Path(root), dataset, clock
        self.service = open_slice(self.root/"archive", dataset, clock=clock)

    def close(self):
        self.service.journal.connection.close()

    def failure(self, source, access_status, detail, *, captured_at):
        value = {"source_id": source["id"], "url": source["url"], "access_status": access_status,
                 "detail": detail, "captured_at": captured_at, "entity_id": source.get("entity_id"),
                 "metadata_available": False, "full_text_available": False, "activity_state": "unknown_access_blocked"}
        return self.service.journal.append("collector_failure", stable("failure", source["id"], captured_at, detail), value)

    def store(self, source, response, *, captured_at, limit=250):
        parsed = parse_source(source["adapter"], response.url, response.payload,
                              content_type=response.content_type, entity_id=source.get("entity_id"), limit=limit,
                              default_classification=source.get("classification", "unclassified"), display_name=source.get("name"))
        with self.service.journal.atomic():
            version = self.service.documents.store_capture(CapturedPage(
                response.url, source.get("name") or source["id"], response.payload, response.content_type,
                "public", "public_source_personal_research", "manual_source_expansion_v02", None, None, captured_at,
                {"datasetClass": self.dataset, "access_status": "usable" if parsed["metadata_available"] else "raw_received_no_metadata", "source_id": source["id"],
                 "requested_url": source["url"], "statement_role": source.get("statement_role"),
                 "publication_date_is_capture_time": False}))
            document = asdict(version)
            self.service.journal.append("collector_document_version", version.id, document)
            readable = parsed.get("readable_text")
            if readable:
                self.service.documents.store_clean_representation(document_id=version.document_id,
                    original_version_id=version.id, cleaner_version="source-expansion-v02", markdown=readable)
            capture = {"id": stable("collector_capture", source["id"], version.id, captured_at),
                       "source_id": source["id"], "version_id": version.id, "document_id": version.document_id,
                       "content_sha256": version.content_sha256, "source_url": response.url,
                       "captured_at": captured_at, "access_status": "usable" if parsed["metadata_available"] else "raw_received_no_metadata",
                       "metadata_available": parsed["metadata_available"], "full_text_available": bool(readable) or any(item["full_text_available"] for item in parsed["items"]),
                       "item_count": len(parsed["items"]), "discovered_count": parsed["total_discovered"],
                       "truncated": parsed["truncated"], "entity_id": source.get("entity_id"),
                       "adapter": source["adapter"], "statement_role": source.get("statement_role"),
                       "discovered_sources": parsed["discovered_sources"], "author_candidates": parsed["author_candidates"],
                       "pagination": parsed["pagination"], "youtube_channel": parsed.get("youtube_channel"),
                       "person_discovery": parsed.get("person_discovery"), "extractor_revision": "source-expansion-v02.1"}
            old = self.service.journal.get("collector_capture", capture["id"])
            if old:
                return old
            self.service.journal.append("collector_capture", capture["id"], capture)
            for item in parsed["items"]:
                observation_id = stable("collector_observation", capture["id"], item["record_locator"])
                trace = self.service.trace("collector_projection:"+observation_id, {
                    "capture_id": capture["id"], "source_id": source["id"], "source_url": response.url,
                    "document_id": version.document_id, "version_id": version.id,
                    "content_sha256": version.content_sha256, "record_locator": item["record_locator"], "item": item})
                self.service.journal.append("collector_observation", observation_id, {
                    "id": observation_id, "capture_id": capture["id"], "source_id": source["id"],
                    "source_url": response.url, "observed_at": captured_at,
                    "document_id": version.document_id, "version_id": version.id,
                    "content_sha256": version.content_sha256, "item": item,
                    "statement_role": source.get("statement_role", "unclassified_statement"),
                    "independent_evidence_assessed": False, **trace})
            return capture

    def observations(self):
        return self.service.journal.records("collector_observation")

    def document_versions(self):
        return self.service.journal.records("collector_document_version")

    def events(self, *, start: date | None = None, end: date | None = None):
        groups, by_key = [], {}
        bindings = {row["observation_id"]: row for row in self.service.journal.records("collector_entity_binding")
                    if row.get("identity_state") == "supported"}
        for observation in self.observations():
            item = observation["item"]
            if item["kind"] == "repository_commit_metadata":
                continue
            published = item["published_at"]
            if published:
                value = datetime.fromisoformat(published.replace("Z", "+00:00"))
                day = value.astimezone(ZoneInfo("Asia/Shanghai")).date() if value.tzinfo else value.date()
                if start and day < start or end and day > end:
                    continue
            keys = item["event_keys"] or ["observation:"+observation["id"]]
            matches = {by_key[key] for key in keys if key in by_key}
            if matches:
                group_id = min(matches)
                for other in sorted(matches-{group_id}):
                    groups[group_id].extend(groups[other]); groups[other] = []
                    for key in by_key:
                        if by_key[key] == other:
                            by_key[key] = group_id
            else:
                group_id = len(groups); groups.append([])
            groups[group_id].append(observation)
            for key in keys:
                by_key[key] = group_id
        events = []
        for rows in groups:
            if not rows:
                continue
            keys = sorted({key for row in rows for key in row["item"]["event_keys"]})
            preferred = sorted(keys, key=lambda key: (0 if key.startswith("release:") else 1 if key.startswith("doi:") else 2 if key.startswith("arxiv:") else 3, key))[0] if keys else rows[0]["id"]
            refs = {(row["source_id"], row["version_id"], row["item"]["record_locator"]): {
                "source_id": row["source_id"], "source_url": row["source_url"], "document_id": row["document_id"],
                "version_id": row["version_id"], "content_sha256": row["content_sha256"],
                "record_locator": row["item"]["record_locator"], "observation_id": row["id"],
                "statement_role": row["statement_role"], "published_at": row["item"]["published_at"]} for row in rows}
            events.append({"id": stable("collector_event", preferred), "title": rows[0]["item"]["title"],
                           "resolution_keys": keys, "resolution_basis": "shared_explicit_work_release_or_canonical_uri",
                           "observations": [row["id"] for row in rows], "source_versions": list(refs.values()),
                           "deduplicated_source_count": len({row["source_id"] for row in rows}),
                           "statement_roles": sorted({row["statement_role"] for row in rows}),
                           "classifications": sorted({row["item"]["classification"] for row in rows}),
                           "entity_ids": sorted({entity for row in rows for entity in [
                               row["item"].get("entity_id") or bindings.get(row["id"], {}).get("entity_id")] if entity}),
                           "window_state": "date_unknown" if all(row["item"]["published_at"] is None for row in rows) else "in_window",
                           "independent_evidence_assessed": False, "verification_state": "candidate",
                           "canonical_facts_modified": False})
        return sorted(events, key=lambda row: row["id"])


def coverage_report(sources, archive, *, as_of):
    captures = archive.service.journal.records("collector_capture")
    failures = archive.service.journal.records("collector_failure")
    observations = archive.observations()
    bindings = {row["observation_id"]: row for row in archive.service.journal.records("collector_entity_binding")
                if row.get("identity_state") == "supported"}
    rows = []
    for source in sources:
        good = [row for row in captures if row["source_id"] == source["id"]]
        failed = [row for row in failures if row["source_id"] == source["id"]]
        latest_good = max(good, key=lambda row: row["captured_at"]) if good else None
        latest_failure = max(failed, key=lambda row: row["captured_at"]) if failed else None
        blocked = latest_failure if latest_failure and (not latest_good or latest_failure["captured_at"] >= latest_good["captured_at"]) else None
        bound = [row for row in observations if row["source_id"] == source["id"] and (
            row["item"].get("entity_id") or bindings.get(row["id"], {}).get("entity_id"))]
        rows.append({"source_id": source["id"], "url": source["url"], "adapter": source["adapter"],
                     "classification": source.get("classification"), "statement_role": source.get("statement_role"),
                     "discovery_status": "known_source", "metadata_available": bool(latest_good and latest_good["metadata_available"]),
                     "full_text_available": bool(latest_good and latest_good["full_text_available"]),
                     "access_status": blocked["access_status"] if blocked else latest_good["access_status"] if latest_good else "not_attempted",
                     "last_success_at": latest_good["captured_at"] if latest_good and latest_good["metadata_available"] else None,
                     "last_failure": blocked, "as_of": as_of, "freshness_basis": "saved_capture_time_not_publication_time",
                     "entity_linked_observations": len(bound), "observations": sum(row["source_id"] == source["id"] for row in observations),
                     "provenance_state": "version_hash_and_record_locator" if good else "no_usable_capture",
                     "activity_state": "unknown_access_blocked" if blocked else "unknown_no_parsed_metadata" if latest_good and not latest_good["metadata_available"] else "observations_available" if good else "unknown_not_attempted",
                     "pagination": latest_good.get("pagination", {}) if latest_good else {},
                     "discovered_candidates": sum(len(row["discovered_sources"])+len(row["author_candidates"]) for row in good),
                     "truncated": any(row["truncated"] for row in good), "automatic_capture": False})
    return {"as_of": as_of, "sources": rows, "denominator": len(rows),
            "metadata_available_sources": sum(row["metadata_available"] for row in rows),
            "full_text_available_sources": sum(row["full_text_available"] for row in rows),
            "sources_with_entity_linked_observations": sum(row["entity_linked_observations"] > 0 for row in rows),
            "blocked_failed_sources": sum(row["last_failure"] is not None for row in rows),
            "whole_inventory_complete": False, "activity_inferred_from_failure": False}
