from __future__ import annotations

import copy
from contextlib import contextmanager

from getinfo.application.permissions import digest
from getinfo.application.research import ResearchApplication
from getinfo.discovery.materials import WorkspaceResearch
from getinfo.research_slice.assertions import bounds, date, instant, key, latest
from getinfo.research_slice.journal import Journal
from getinfo.research_slice.service import SliceService


class ArticleJournal(Journal):
    """Read-only public article projection, never an import into domain truth.

    Only article-to-article assertions backed by exact public source versions
    cross this boundary. Private notes and unrelated journal kinds stay local.
    """

    def __init__(self, connection, documents, clock, *, as_of):
        super().__init__(connection, "grounded", clock, read_only=True)
        rows = connection.execute(
            "SELECT i.document_id, i.version_id FROM wb_items i "
            "JOIN source_document_versions_v2 v ON v.id=i.version_id AND v.document_id=i.document_id "
            "JOIN source_document_records_v2 d ON d.id=i.document_id "
            "WHERE v.privacy_scope='public' AND d.privacy_scope='public'")
        current = dict(rows)
        self.versions = {
            row["id"]: documents.get_original(row["id"])
            for row in connection.execute(
                "SELECT id, document_id FROM source_document_versions_v2 WHERE privacy_scope='public'")
            if row["document_id"] in current}
        snapshots = {}
        for document_id, version_id in current.items():
            version = self.versions[version_id]
            snapshots[document_id] = {
                "ref": {"id": document_id, "kind": "document"}, "displayName": version.title,
                "aliases": [], "canonicalUrl": version.source_url, "identityState": "resolved",
                "asOf": date(version.captured_at), "freshness": "unknown", "tracking": "not_tracked",
                "portrait": None, "workMetadata": None, "currentFactRefs": [], "historyAvailable": False,
                "researchDirectionRefs": [], "recommendedWorkRefs": [], "directory": None,
                "sourceChannels": [{"type": "captured_document", "url": version.source_url,
                                    "captureStatus": "success", "lastSuccess": date(version.captured_at)}],
                "gaps": [{"code": "document_only", "detail": "Stored article identity; no inferred author, affiliation or research claim"}],
                "origin": "repository_derived", "provenance": {"/": [{
                    "record": "source_document_versions_v2:" + version.id, "path": ""}]}}
        evidence = {}
        for value in super().records("evidence"):
            source = value.get("source", {})
            version = self.versions.get(source.get("versionId"))
            if (version and source.get("kind") == "document_version"
                    and source.get("documentId") == version.document_id
                    and source.get("contentHash") == version.content_sha256):
                evidence[value["id"]] = value
        cutoff = instant(as_of)
        revisions = [value for value in super().records("assertion")
                     if value["recordedAt"] is None or bounds(value["recordedAt"])[1] <= cutoff]
        heads = latest(revisions, as_of)
        assertions = {}
        for value in revisions:
            endpoints = [value["subject"]]
            if value["object"]["kind"] == "reference":
                endpoints.append(value["object"]["ref"])
            if (all(obj == snapshots.get(obj["id"], {}).get("ref") for obj in endpoints)
                    and value["evidenceIds"] and all(eid in evidence for eid in value["evidenceIds"])):
                assertions[key(value)] = value
        # An excluded head must not make an older public revision current again.
        excluded_heads = {value["id"] for value in heads if key(value) not in assertions}
        assertions = {ref: value for ref, value in assertions.items() if value["id"] not in excluded_heads}

        def public_use(use):
            target = use["target"]
            return target["kind"] in {"assertion", "hypothesis"} and key(target) in assertions

        for value in evidence.values():
            value["uses"] = [use for use in value["uses"] if public_use(use)]
        signals = {}
        for value in super().records("signal"):
            version = self.versions.get(value.get("documentVersionId"))
            if (version and value["documentId"] == version.document_id
                    and value["sourceUrl"] in (None, version.source_url)
                    and value["involvedObjects"] and all(
                        item["object"] == snapshots.get(item["object"]["id"], {}).get("ref")
                        for item in value["involvedObjects"])
                    and value["evidenceIds"] and all(eid in evidence for eid in value["evidenceIds"])
                    and not value["threadIds"] and not value["questionIds"]):
                signals[value["id"]] = value
        sources = {}
        metadata = {}
        for version in self.versions.values():
            fields = {"documentId": version.document_id, "versionId": version.id,
                      "contentHash": version.content_sha256, "title": version.title,
                      "sourceUrl": version.source_url, "capturedAt": version.captured_at,
                      "publishedAt": version.raw.get("article_metadata", {}).get("published_at")}
            metadata[version.id] = fields
            record_id = "source_document_versions_v2:" + version.id
            sources[record_id] = {"recordId": record_id, "table": "source_document_versions_v2",
                                  "fields": fields, "sha256": digest(fields)}
        for value in super().records("source_record"):
            if value["recordId"].startswith("source_document_versions_v2:"):
                continue
            fields = value["fields"]
            if not isinstance(fields, dict) or value.get("sha256") != digest(fields):
                continue
            expected = metadata.get(fields.get("versionId"))
            if expected and all(k in expected and v == expected[k] for k, v in fields.items()):
                sources[value["recordId"]] = value
                continue
            quoted = next((e for e in evidence.values()
                           if value["recordId"] == "captured_quote:" + e["id"]), None)
            if quoted and set(fields) == {"versionId", "representationId", "representationHash", "quote", "startOffset", "endOffset"}:
                rep = connection.execute(
                    "SELECT original_version_id, representation_sha256 FROM source_document_representations_v2 WHERE id=?",
                    (fields["representationId"],)).fetchone()
                if (rep and fields["versionId"] == rep["original_version_id"] == quoted["source"]["versionId"]
                        and fields["representationHash"] == rep["representation_sha256"]
                        and fields["quote"] == quoted["quote"]
                        and type(fields["startOffset"]) is int and type(fields["endOffset"]) is int
                        and 0 <= fields["startOffset"] < fields["endOffset"]
                        and fields["endOffset"] - fields["startOffset"] == len(fields["quote"])):
                    sources[value["recordId"]] = value
        self._records = {
            "snapshot": snapshots, "assertion": assertions, "evidence": evidence,
            "signal": signals, "source_record": sources,
            "evidence_use": {str(i): value for i, value in enumerate(super().records("evidence_use"))
                             if value["evidenceId"] in evidence and public_use(value["use"])}}

    def get(self, kind, key):
        if kind == "export_repositoryDocuments":
            ref = super().get(kind, key)
            if (isinstance(ref, dict) and isinstance(ref.get("path"), str)
                    and ref.get("record") in self._records["source_record"]):
                return {"record": ref["record"], "path": ref["path"]}
            return None
        return copy.deepcopy(self._records.get(kind, {}).get(key))

    def records(self, kind):
        return copy.deepcopy(list(self._records.get(kind, {}).values()))


@contextmanager
def article_application(store):
    with WorkspaceResearch(store).application(read_only=True) as workspace:
        journal = ArticleJournal(workspace.journal.connection, workspace.slice.documents,
                                 workspace.journal.clock, as_of=workspace.as_of)
        yield ResearchApplication(SliceService(journal, workspace.slice.documents), as_of=workspace.as_of)
