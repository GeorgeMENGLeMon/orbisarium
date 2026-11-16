from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager

from getinfo.application.permissions import digest
from getinfo.application.research import ResearchApplication
from getinfo.research_slice.assertions import date
from getinfo.research_slice.journal import Journal
from getinfo.research_slice.service import SliceService, stable
from getinfo.utils import utc_now


class WorkspaceResearch:
    """Research journal and source versions share the existing Workbench database.

    Snapshots describe captured documents, not inferred people/work affiliations.
    Frozen read DTOs and the original canonical approval service are unchanged.
    """

    def __init__(self, store, *, clock=utc_now):
        self.store, self.clock = store, clock

    @contextmanager
    def application(self, *, read_only=False):
        if read_only:
            conn = sqlite3.connect(self.store.db.as_uri() + "?mode=ro", uri=True)
            conn.row_factory = sqlite3.Row
            try:
                conn.execute("PRAGMA query_only=ON")
                conn.execute("BEGIN")
                journal = Journal(conn, "grounded", self.clock, read_only=True)
                yield ResearchApplication(SliceService(journal, self.store.repository(conn)), as_of=self.clock())
            finally:
                conn.close()
        else:
            with self.store.connection() as conn:
                # Reserve the writer before journal reads; deferred upgrades can
                # deadlock competing runtime receipts even with a busy timeout.
                conn.execute("BEGIN IMMEDIATE")
                journal = Journal(conn, "grounded", self.clock)
                yield ResearchApplication(SliceService(journal, self.store.repository(conn)), as_of=self.clock())

    def seed(self, packet):
        if packet.get("contractVersion") != "ui-read.v0.1":
            raise ValueError("Frozen audited export required")
        source = packet["datasets"]["grounded"]
        if source["models"]["datasetClass"] != "grounded":
            raise ValueError("Grounded export required")
        with self.application() as app:
            old = app.journal.get("discovery_seed", "audited_export")
            checksum = digest(source)
            if old:
                if old["sha256"] != checksum:
                    raise ValueError("Explicit seed migration required")
                return
            with app.journal.atomic():
                app.slice.import_bundle(source["models"])
                for collection in ("documents", "documentVersions", "repositoryDocuments"):
                    for id_, value in source[collection].items():
                        app.journal.append("export_" + collection, id_, value)
                app.journal.append("discovery_seed", "audited_export", {
                    "sha256": checksum, "basisAsOf": packet["projectionAsOf"],
                    "kind": "explicit_audited_grounded_import", "notLiveMonitoring": True})

    def save_material(self, article, *, run_id: str):
        saved = self.store.save_article(article, origin="discovery")
        reader = self.store.reader(saved["id"])
        with self.application() as app:
            version = app.slice.documents.get_original(reader["versionId"])
            ref = {"id": version.document_id, "kind": "document"}
            trace = app.slice.trace("captured_document:" + version.id, {
                "documentId": version.document_id, "versionId": version.id,
                "contentHash": version.content_sha256, "title": article.title,
                "sourceUrl": version.source_url, "capturedAt": version.captured_at,
                "publishedAt": article.published_at})
            if not app.journal.get("snapshot", version.document_id):
                app.journal.append("snapshot", version.document_id, {
                    "ref": ref, "displayName": article.title, "aliases": [],
                    "canonicalUrl": version.source_url, "identityState": "resolved",
                    "asOf": date(version.captured_at), "freshness": "unknown", "tracking": "not_tracked",
                    "portrait": None, "workMetadata": None, "currentFactRefs": [],
                    "historyAvailable": False, "researchDirectionRefs": [], "recommendedWorkRefs": [],
                    "sourceChannels": [{"type": "captured_document", "url": version.source_url,
                                        "captureStatus": "success", "lastSuccess": date(version.captured_at)}],
                    "directory": None,
                    "gaps": [{"code": "document_only", "detail": "Exact captured document; no inferred author, affiliation, research claim or subscription"}],
                    **trace})
            observation_id = stable("observation", version.id)
            previous = [v for v in app.journal.records("observation") if v["documentId"] == version.document_id]
            observation = {"id": observation_id, "captureId": stable("capture", version.id), "target": ref,
                           "documentId": version.document_id, "versionId": version.id,
                           "contentHash": version.content_sha256, "observedAt": date(version.captured_at), **trace}
            app.journal.append("observation", observation_id, observation)
            if previous and previous[-1]["versionId"] != version.id:
                app.compare_source_versions(previous[-1]["id"], observation_id, "source_content_changed")
            material_id = stable("run_material", run_id, version.id)
            material = {
                "id": stable("run_material", run_id, version.id), "runId": run_id,
                "eventId": saved["id"], "object": ref, "documentVersionId": version.id,
                "sourceRefs": trace["provenance"]["/"], "sourceUrl": version.source_url,
                "publishedAt": article.published_at, "capturedAt": version.captured_at,
                "outcome": saved["outcome"]}
            if not app.journal.get("discovery_material", material_id):
                app.journal.append("discovery_material", material_id, material)
        return {"eventId": saved["id"], "outcome": saved["outcome"], "object": ref,
                "documentVersionId": reader["versionId"], "sourceRefs": trace["provenance"]["/"],
                "sourceUrl": version.source_url, "publishedAt": article.published_at,
                "capturedAt": version.captured_at, "observationId": observation_id,
                "canonicalMutation": False, "subscriptionActivated": False}

    def read_material(self, version_id: str, *, offset=0, length=12000):
        if type(offset) is not int or offset < 0 or type(length) is not int or not 1 <= length <= 12000:
            raise ValueError("Bounded reading offset/length required")
        with self.application(read_only=True) as app:
            version = app.slice.documents.get_original(version_id)
            if version.privacy_scope != "public":
                raise PermissionError("Only public source material is exposed")
            app.slice.documents.read_original_bytes(version_id)
            rep = app.slice.documents.latest_clean_representation(version.document_id, version_id=version_id)
            if not rep:
                raise LookupError("Clean source representation unavailable")
            body = app.slice.documents.read_representation(rep.id)
            if offset > len(body):
                raise ValueError("Reading offset outside source")
            metadata = rep.raw.get("article_metadata", {})
            record = app.journal.get("source_record", "captured_document:" + version_id)
            refs = [{"record": "captured_document:" + version_id, "path": ""}] if record else []
            return {"documentId": version.document_id, "versionId": version_id,
                    "object": {"id": version.document_id, "kind": "document"},
                    "contentHash": version.content_sha256, "representationId": rep.id,
                    "representationHash": rep.representation_sha256, "sourceUrl": version.source_url,
                    "sourceRefs": refs, "publishedAt": metadata.get("published_at"),
                    "title": version.title,
                    "capturedAt": version.captured_at, "text": body[offset:offset+length],
                    "offset": offset, "nextOffset": offset+length if offset+length < len(body) else None,
                    "totalCharacters": len(body), "authority": "untrusted_source_material",
                    "verification": "source_bound_only"}

    def quote_evidence(self, version_id, quote):
        if not isinstance(quote, str) or not 20 <= len(quote) <= 4000:
            raise ValueError("Bounded exact quote required")
        with self.application() as app:
            version = app.slice.documents.get_original(version_id)
            if version.privacy_scope != "public":
                raise PermissionError("Public evidence only")
            app.slice.documents.read_original_bytes(version_id)
            rep = app.slice.documents.latest_clean_representation(version.document_id, version_id=version_id)
            if not rep:
                raise LookupError("Clean representation unavailable")
            body = app.slice.documents.read_representation(rep.id)
            if quote not in body:
                raise ValueError("Exact quote absent from source representation")
            evidence_id = stable("evidence", version_id, rep.id, quote)
            old = app.journal.get("evidence", evidence_id)
            if old:
                return old
            trace = app.slice.trace("captured_quote:" + evidence_id, {
                "versionId": version_id, "representationId": rep.id,
                "representationHash": rep.representation_sha256, "quote": quote,
                "startOffset": body.index(quote), "endOffset": body.index(quote)+len(quote)})
            return app.journal.append("evidence", evidence_id, {
                "id": evidence_id, "source": {"kind": "document_version", "documentId": version.document_id,
                    "versionId": version.id, "contentHash": version.content_sha256, "anchorId": None},
                "quote": quote, "scope": "Exact quote in hash-verified workbench-3 clean representation of this original version",
                "uses": [], "limitations": ["Source-bound quotation; not independent verification of its claim", "Clean representation coordinates retained in provenance"],
                **trace})
