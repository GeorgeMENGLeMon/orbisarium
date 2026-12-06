"""Trusted-host bridge for already captured public versions; never an agent tool."""
from __future__ import annotations

from getinfo.research_slice.assertions import date
from getinfo.research_slice.service import stable
from getinfo.sources.identity import canonicalize_url
from getinfo.workbench.ingest import public_asset_url


class CollectorObservationBridge:
    def __init__(self, application, allowed_urls: dict[str, list[str]], *, allow_identity_candidates=False):
        self.app = application
        self.allowed, self.identity_candidates = {}, set()
        for target, urls in allowed_urls.items():
            snapshot = application.slice.snapshot_seed(target)
            candidate = snapshot["identityState"] == "candidate" and allow_identity_candidates
            if snapshot["identityState"] != "resolved" and not candidate or not urls:
                raise ValueError("Resolved existing target and host allowlist required")
            if any(not public_asset_url(url, url) for url in urls):
                raise ValueError("Public URLs required")
            self.allowed[target] = {canonicalize_url(url) for url in urls}
            if candidate:
                self.identity_candidates.add(target)
            else:
                application.slice.track(target, allowed_urls=sorted(self.allowed[target]),
                                        reason="Explicit manual source-expansion pilot; no scheduler or network tool")

    def observe(self, target_id, version_id, request_id):
        if target_id not in self.allowed:
            raise PermissionError("Target not host-approved")
        if not request_id.strip() or len(request_id) > 128:
            raise ValueError("Bounded immutable request ID required")
        version = self.app.slice.documents.get_original(version_id)
        if canonicalize_url(version.source_url) not in self.allowed[target_id]:
            raise PermissionError("Source URL not host-approved")
        if version.privacy_scope != "public":
            raise PermissionError("Public version required")
        if version.raw.get("datasetClass") != self.app.dataset:
            raise ValueError("Capture dataset does not match the application dataset")
        metadata = version.raw.get("capture_metadata", {}).get("raw", {})
        if not metadata:
            metadata = version.raw.get("raw", version.raw)
        if metadata.get("access_status") != "usable":
            raise ValueError("Rejected capture cannot produce an observation")
        text = self.app.slice.documents.read_original_bytes(version_id).decode("utf-8", errors="replace")
        if not text.strip() or (len(text) < 2000 and any(value in text.lower() for value in ("sign in to continue", "verify you are human", "captcha"))):
            raise ValueError("Unusable public capture")
        capture_id = stable("capture", target_id, request_id)
        old = self.app.journal.get("capture", capture_id)
        if old:
            if old["inputHash"] != version.content_sha256 or old["documentVersionId"] != version_id:
                raise ValueError("Immutable capture request conflict")
            return self.app.journal.get("observation", old["observationId"])
        if sum(row["target"]["id"] == target_id for row in self.app.journal.records("capture")) >= 2:
            raise ValueError("Host observation budget exhausted")
        with self.app.journal.atomic():
            target = self.app.slice.snapshot_seed(target_id)["ref"]
            trace = self.app.slice.trace("public_capture:"+capture_id, {
                "target": target, "sourceUrl": version.source_url, "documentId": version.document_id,
                "versionId": version_id, "contentHash": version.content_sha256,
                "capturedAt": version.captured_at, "captureMethod": version.capture_method})
            observation = {"id": stable("observation", capture_id, version_id), "captureId": capture_id,
                           "target": target, "documentId": version.document_id, "versionId": version_id,
                           "contentHash": version.content_sha256, "observedAt": date(version.captured_at), **trace}
            self.app.journal.append("capture", capture_id, {
                "id": capture_id, "target": target, "state": "success", "detail": "Host-approved saved public version",
                "inputHash": version.content_sha256, "documentVersionId": version_id,
                "observationId": observation["id"], **trace})
            self.app.journal.append("observation", observation["id"], observation)
            return observation

    def candidate_signal(self, observation_id, *, title, publication_date=None):
        observation = self.app.journal.get("observation", observation_id)
        if not observation or not title.strip():
            raise ValueError("Existing observation and review title required")
        version = self.app.slice.documents.get_original(observation["versionId"])
        candidate_id = stable("candidate_signal", observation_id, title, publication_date or "")
        old = self.app.journal.get("collector_candidate_signal", candidate_id)
        if old:
            return old
        history = [row for row in self.app.journal.records("observation") if row["target"] == observation["target"]
                   and row["documentId"] == observation["documentId"] and row["id"] != observation_id]
        value = {"id": candidate_id, "title": title, "signalType": "public_occurrence_review", "state": "candidate",
                 "involvedObjects": [{"object": observation["target"], "role": "subject_of_review"}],
                 "occurredAt": None, "publishedAt": date(publication_date) if publication_date else None,
                 "observedAt": observation["observedAt"], "recordedAt": date(max(self.app.journal.clock(), version.captured_at)),
                 "timeBasis": "published" if publication_date else "observed", "sourceUrl": version.source_url,
                 "documentId": version.document_id, "documentVersionId": version.id,
                 "threadIds": [], "questionIds": [], "evidenceIds": [], "interpretationState": "unavailable",
                 "gaps": [{"code": "approval_required", "detail": "Occurrence not verified; no canonical fact change"}]
                         + ([] if history else [{"code": "insufficient_history", "detail": "First observation is not a fabricated before/after change"}])
                         + ([{"code": "identity_pending", "detail": "Existing candidate identity has not been canonically resolved or subscribed"}]
                            if observation["target"]["id"] in self.identity_candidates else []),
                 "origin": observation["origin"], "provenance": observation["provenance"]}
        return self.app.journal.append("collector_candidate_signal", candidate_id, {
            "id": candidate_id, "view": value, "review_state": "pending_approval",
            "history_state": "prior_observation_available" if history else "insufficient_history",
            "observation_id": observation_id, "canonicalMutation": False,
            "verified_signal_id": None, "assertion_revision": None})
