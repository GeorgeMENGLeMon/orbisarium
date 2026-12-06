from __future__ import annotations

import copy
import json
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator
from urllib.parse import urlsplit

from getinfo.application.contracts import AnalysisInput, Dataset, JsonObject, ProposalDraft, ProposalKind, SearchIntent
from getinfo.application.permissions import ApprovalAuthority, ApprovalGrant, ApprovalRequired, digest
from getinfo.research_slice.assertions import date, instant, key, validate_assertion
from getinfo.research_slice.demo import open_slice
from getinfo.research_slice.journal import Journal
from getinfo.research_slice.read import ReadModels
from getinfo.research_slice.service import SliceService, stable
from getinfo.source_documents.repository import SourceDocumentRepository
from getinfo.utils import utc_now


@dataclass(frozen=True)
class AllowedSource:
    id: str
    entity_id: str
    url: str
    pages: tuple[str, ...]


class ResearchApplication:
    """Narrow operations over existing read-slice/Dossier persistence.

    Construction is explicit: never opens the Workbench DB or enables crawling.
    Read DTOs keep the frozen contract; command envelopes are application records.
    """

    def __init__(self, slice_service: SliceService, *, as_of: str,
                 approvals: ApprovalAuthority | None = None):
        instant(as_of)
        self.slice, self.journal = slice_service, slice_service.journal
        self.read = ReadModels(slice_service)
        self.dataset: Dataset = self.journal.dataset
        self.as_of = as_of
        self.approvals = approvals or ApprovalAuthority()
        self._allowed: dict[str, AllowedSource] = {}

    @classmethod
    def prepare_export(cls, root: Path, packet: JsonObject, dataset: Dataset, *, clock=utc_now):
        if packet.get("contractVersion") != "ui-read.v0.1" or dataset not in {"grounded", "synthetic"}:
            raise ValueError("explicit dataset and frozen contract required")
        data = packet["datasets"][dataset]
        if data["models"]["datasetClass"] != dataset:
            raise ValueError("dataset namespace mismatch")
        # Import records with unknown recordedAt at the export's replay cutoff,
        # not wall time (which would hide them from this fixed-as-of projection).
        service = open_slice(root, dataset, clock=lambda: packet["projectionAsOf"])
        try:
            with service.journal.atomic():
                service.import_bundle(data["models"])
                for collection in ("documents", "documentVersions", "repositoryDocuments"):
                    for id_, value in data[collection].items():
                        service.journal.append("export_" + collection, id_, value)
                service.journal.append("export_metadata", "metadata", {
                    "contractVersion": packet["contractVersion"], "datasetClass": dataset,
                    "projectionAsOf": packet["projectionAsOf"], "bodyAvailability": data["bodyAvailability"],
                    "inputHash": digest(data)})
            service.journal.clock = clock
            return cls(service, as_of=packet["projectionAsOf"])
        except Exception:
            service.journal.connection.close()
            raise

    @classmethod
    @contextmanager
    def connect(cls, root: Path, dataset: Dataset, *, clock=utc_now) -> Iterator[ResearchApplication]:
        """Open a prepared isolated store; HTTP reads never initialize or import."""
        conn = sqlite3.connect(f"file:{Path(root).resolve() / 'data/slice.sqlite'}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        try:
            # Check before Journal construction, which would otherwise create an empty journal.
            row = conn.execute("SELECT raw_json FROM research_dossiers WHERE slug=?",
                               ("read_slice_journal_" + dataset,)).fetchone()
            if row is None:
                raise ValueError("prepared dataset required")
            journal = Journal(conn, dataset, clock)
            metadata = journal.get("export_metadata", "metadata")
            if metadata is None or metadata["datasetClass"] != dataset:
                raise ValueError("prepared export metadata required")
            app = cls(SliceService(journal, SourceDocumentRepository(conn, object_root=Path(root) / "objects", dialect="sqlite")),
                      as_of=metadata["projectionAsOf"])
            yield app
        finally:
            conn.close()

    def close(self) -> None:
        self.journal.connection.close()

    def _get(self, kind: str, id_: str) -> JsonObject:
        value = self.journal.get(kind, id_)
        if value is None:
            raise LookupError(f"unknown {kind}: {id_}")
        return value

    def get_entity_snapshot(self, entity_id: str) -> JsonObject:
        self._get("snapshot", entity_id)
        return self.read.snapshot(entity_id, self.as_of)

    def find_entity(self, query: str, limit: int = 20) -> list[JsonObject]:
        return [self.get_entity_snapshot(i["object"]["id"])
                for i in self.search_library(query, "graph_find", limit)["groups"]["matches"]["items"]]

    def search_library(self, query: str, intent: SearchIntent = "library", limit: int = 20) -> JsonObject:
        if len(query) > 512:
            raise ValueError("query exceeds 512 characters")
        return self.read.search(query, self.as_of, intent=intent, limit=limit)

    def get_local_neighborhood(self, entity_id: str, *, include_history: bool = False,
                               include_candidates: bool = False, include_hypotheses: bool = False,
                               max_hops: int = 1, node_limit: int = 20) -> JsonObject:
        self._get("snapshot", entity_id)
        return self.read.neighborhood(entity_id, self.as_of, include_history=include_history,
                                      include_candidates=include_candidates, include_hypotheses=include_hypotheses,
                                      max_hops=max_hops, node_limit=node_limit)

    def get_signal(self, signal_id: str) -> JsonObject:
        return self._get("signal", signal_id)

    def get_signals(self, entity_id: str | None = None) -> list[JsonObject]:
        if entity_id:
            self._get("snapshot", entity_id)
        return [s for s in self.read.signals() if not entity_id or
                any(i["object"]["id"] == entity_id for i in s["involvedObjects"])]

    def get_research_question(self, question_id: str) -> JsonObject:
        self._get("question", question_id)
        return self.read.question(question_id)

    def get_research_thread(self, thread_id: str) -> JsonObject:
        self._get("thread", thread_id)
        return self.read.thread(thread_id)

    def list_research_questions(self, entity_id: str | None = None) -> list[JsonObject]:
        if entity_id:
            self._get("snapshot", entity_id)
        return [self.read.question(q["id"]) for q in self.journal.records("question")
                if not entity_id or any(o["id"] == entity_id for o in q["linkedObjects"])]

    def get_evidence(self, evidence_id: str) -> JsonObject:
        self._get("evidence", evidence_id)
        return next(e for e in self.read.evidence() if e["id"] == evidence_id)

    def get_assertion(self, assertion_id: str, revision: int) -> JsonObject:
        self._get("assertion", f"{assertion_id}@{revision}")
        value = next((a for a in self.read.assertions(self.as_of)
                      if a["id"] == assertion_id and a["revision"] == revision), None)
        if value is None:
            raise LookupError("assertion revision absent at projection cutoff")
        return value

    def get_relation(self, relation_id: str) -> JsonObject:
        value = next((r for r in self.read.relations(self.as_of, include_history=True) if r["id"] == relation_id), None)
        if value is None:
            raise LookupError("unknown relation: " + relation_id)
        return value

    def get_document_version(self, version_id: str) -> JsonObject:
        exported = self.journal.get("export_documentVersions", version_id)
        if exported:
            return exported  # body=None and omissionReason remain explicit.
        try:
            version = self.slice.documents.get_original(version_id)
        except (ValueError, LookupError) as exc:
            raise LookupError("unknown document version: " + version_id) from exc
        text = self.slice.documents.read_original_bytes(version_id).decode("utf-8")
        return {"id": version.id, "documentId": version.document_id, "contentHash": version.content_sha256,
                "body": text, "format": "untrusted_text", "datasetClass": self.dataset,
                "sourceUrl": version.source_url}

    def get_repository_document(self, document_id: str) -> JsonObject:
        return self._get("export_repositoryDocuments", document_id)

    def resolve_source(self, ref: JsonObject):
        record = self._get("source_record", ref["record"])
        value = record["fields"]
        path = ref["path"]
        if path and not path.startswith("/"):
            raise ValueError("JSON pointer must begin with slash")
        for part in path.lstrip("/").split("/") if path else []:
            part = part.replace("~1", "/").replace("~0", "~")
            try:
                value = value[int(part)] if isinstance(value, list) else value[part]
            except (KeyError, IndexError, TypeError, ValueError) as exc:
                raise LookupError("unresolved source pointer") from exc
        return copy.deepcopy(value)

    def _validate_refs(self, objects, evidence_ids, source_refs) -> None:
        for obj in objects:
            if self.get_entity_snapshot(obj["id"])["ref"] != obj:
                raise ValueError("typed object mismatch")
        for eid in evidence_ids:
            self.get_evidence(eid)
        for ref in source_refs:
            self.resolve_source(ref)
        if not evidence_ids and not source_refs:
            raise ValueError("source-bounded material required")

    def analysis_material(self, entity_id: str) -> JsonObject:
        graph = self.get_local_neighborhood(entity_id)
        relations = [self.get_relation(id_) for id_ in graph["relationIds"]]
        ids = sorted({eid for r in relations for eid in r["evidenceIds"]})
        return {"datasetClass": self.dataset, "snapshot": self.get_entity_snapshot(entity_id),
                "neighborhood": graph, "relations": relations,
                "evidence": [self.get_evidence(eid) for eid in ids],
                "questions": self.list_research_questions(entity_id)}

    def configure_source(self, source: AllowedSource) -> None:
        parts = urlsplit(source.url)
        if parts.scheme != "https" or not parts.hostname or parts.username or parts.fragment:
            raise ValueError("approved HTTPS source required")
        if not source.pages or len(source.pages) > 2 or any(len(p.encode()) > 200_000 for p in source.pages):
            raise ValueError("bounded deterministic input required")
        self._get("snapshot", source.entity_id)
        old = self._allowed.get(source.id)
        if old and old != source:
            raise ValueError("source configuration immutable")
        self.slice.track(source.entity_id, allowed_urls=[source.url], reason="Host-approved deterministic local capture")
        self._allowed[source.id] = source

    def capture_allowed_source(self, source_id: str, request_id: str) -> JsonObject:
        source = self._allowed.get(source_id)
        if source is None:
            raise PermissionError("source not on host allowlist")
        if not request_id.strip() or len(request_id) > 128:
            raise ValueError("bounded request ID required")
        captures = [c for c in self.journal.records("capture") if c["target"]["id"] == source.entity_id]
        id_ = stable("capture", source.entity_id, request_id)
        old = self.journal.get("capture", id_)
        if old:
            return old
        if len(captures) >= len(source.pages):
            raise ValueError("source capture budget exhausted")
        return self.slice.capture(source.entity_id, request_id, source.pages[len(captures)])

    def record_observation(self, capture_id: str) -> JsonObject:
        capture = self._get("capture", capture_id)
        if not capture["observationId"]:
            raise ValueError("failed capture has no Observation")
        return self._get("observation", capture["observationId"])

    def compare_source_versions(self, before_id: str, after_id: str, meaning: str) -> JsonObject | None:
        if len(meaning) > 256:
            raise ValueError("candidate label too long")
        return self.slice.compare(before_id, after_id, meaning)

    def list_candidate_changes(self) -> list[JsonObject]:
        return self.journal.records("candidate_change")

    def propose(self, kind: ProposalKind, draft: JsonObject) -> JsonObject:
        if kind not in {"temporal_fact", "relation", "research_question", "tracking_source", "research_connection"}:
            raise ValueError("unsupported proposal kind")
        value = ProposalDraft.model_validate(draft).model_dump()
        self._validate_refs(value["objectRefs"], value["evidenceIds"], value["sourceRefs"])
        if kind == "research_question" and not (value["answerCriteria"] or "").strip():
            raise ValueError("question answer criteria required")
        if kind not in {"temporal_fact", "relation"} and value["assertion"] is not None:
            raise ValueError("assertion payload only belongs to fact/relation proposals")
        if kind in {"temporal_fact", "relation"}:
            if value["assertion"] is None:
                raise ValueError("assertion draft required")
            a = value["assertion"]
            validate_assertion(a)
            endpoints = [a["subject"]] + ([a["object"]["ref"]] if a["object"]["kind"] == "reference" else [])
            if any(o not in value["objectRefs"] for o in endpoints):
                raise ValueError("all assertion endpoints must be declared in proposal scope")
            self._validate_refs(endpoints,
                                a["evidenceIds"], value["sourceRefs"])
            if a["evidenceIds"] != value["evidenceIds"] or a["subject"] not in value["objectRefs"]:
                raise ValueError("proposal/assertion scope mismatch")
            # Model-supplied verification cannot self-certify a proposal.
            a["verification"].update(state="candidate", basis="not_reviewed", rationale=value["rationale"],
                                     independentCorroboration="not_assessed", assessedOn=None)
        if kind == "tracking_source":
            parts = urlsplit(value["sourceUrl"] or "")
            if parts.scheme != "https" or not parts.hostname or parts.username:
                raise ValueError("candidate HTTPS source required")
        if kind == "research_connection" and not (value["falsification"] or "").strip():
            raise ValueError("research connection needs falsification criterion")
        id_ = stable("proposal", self.dataset, kind, digest(value))
        old = self.journal.get("app_proposal", id_)
        if old:
            return old
        proposal = {"id": id_, "kind": kind, "datasetClass": self.dataset, "state": "pending_approval",
                    "draft": value, "evidenceIds": value["evidenceIds"], "sourceRefs": value["sourceRefs"],
                    "epistemicCategory": value["assertion"]["epistemicCategory"] if value["assertion"] else
                    "research_hypothesis" if kind == "research_connection" else None,
                    "recordedAt": self.journal.clock(), "canonicalMutation": False}
        return self.journal.append("app_proposal", id_, proposal)

    def get_proposal(self, proposal_id: str) -> JsonObject:
        return self._get("app_proposal", proposal_id)

    def list_proposals(self) -> list[JsonObject]:
        return self.journal.records("app_proposal")

    def canonical_state(self) -> JsonObject:
        return {kind: self.journal.records(kind) for kind in
                ("assertion", "question", "question_revision", "thread", "signal")}

    def store_analysis(self, run_id: str, text: str, objects: list, evidence_ids: list,
                       source_refs: list) -> JsonObject:
        draft = AnalysisInput.model_validate({"text": text, "objectRefs": objects,
                                             "evidenceIds": evidence_ids, "sourceRefs": source_refs}).model_dump()
        self._validate_refs(objects, evidence_ids, source_refs)
        previous = [a for a in self.journal.records("app_analysis") if a["runId"] == run_id]
        identical = next((a for a in previous if a["draft"] == draft), None)
        if identical:
            return identical
        revision = len(previous) + 1
        id_ = stable("analysis", self.dataset, run_id, str(revision))
        value = {"id": id_, "runId": run_id, "revision": revision, "status": "draft",
                 "datasetClass": self.dataset, "draft": draft,
                 "supersedesId": previous[-1]["id"] if previous else None,
                 "limitations": ["Tool-bounded interpretation; not a quality-gated formal report"],
                 "recordedAt": self.journal.clock()}
        with self.journal.atomic():
            self.journal.connection.execute(
                "INSERT INTO analysis_artifacts(id,analysis_run_id,run_id,topic_id,status,artifact_json,quality_json,source_event_ids_json,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (id_, run_id, run_id, id_, "draft", json.dumps(value), json.dumps({"status": "not_evaluated"}),
                 "[]", self.journal.clock(), self.journal.clock()))
            self.journal.append("app_analysis", id_, value)
        return value

    def get_analysis(self, artifact_id: str) -> JsonObject:
        return self._get("app_analysis", artifact_id)

    def commit_proposal(self, proposal_id: str, *, approval: ApprovalGrant | None) -> JsonObject:
        proposal = self.get_proposal(proposal_id)
        reviewer = self.approvals.require(proposal, approval)
        if self.journal.get("app_commit", proposal_id):
            raise ApprovalRequired("proposal already committed")
        draft, kind = proposal["draft"], proposal["kind"]
        with self.journal.atomic():
            trace = self.slice.trace("approved_proposal:" + proposal_id, {
                "proposalId": proposal_id, "draft": draft, "reviewer": reviewer,
                "evidenceIds": proposal["evidenceIds"], "sourceRefs": proposal["sourceRefs"]})
            if kind == "research_question":
                qid, tid = stable("question", proposal_id), stable("thread", proposal_id)
                question = {"id": qid, "currentRevision": 1, "revisionIds": [qid + "@1"], "status": "open",
                            "linkedObjects": draft["objectRefs"], "threadIds": [tid],
                            "relevantEvidence": [{"evidenceId": eid, "purpose": "relevant_background"} for eid in draft["evidenceIds"]],
                            "candidateAnswerRefs": [], "reframes": [], "childQuestionIds": [],
                            "nextInvestigationStep": draft["nextInvestigation"], "gaps": [], **trace}
                revision = {"questionId": qid, "revision": 1, "text": draft["text"],
                            "scope": {"objectRefs": draft["objectRefs"], "target": draft["text"], "answerCriteria": draft["answerCriteria"]},
                            "recordedAt": date(self.journal.clock()), "supersedesRevision": None,
                            "changeReason": "Human-approved proposal", **trace}
                thread = {"id": tid, "title": draft["text"], "dossierId": tid, "scope": draft["rationale"], "status": "open",
                          "objectLinks": [{"object": obj, "role": "inquiry_context", "reason": draft["rationale"]} for obj in draft["objectRefs"]],
                          "questionIds": [qid], "signalIds": [], "progress": [],
                          "nextInvestigationStep": draft["nextInvestigation"], "gaps": [], **trace}
                self.journal.append("thread", tid, thread)
                self.journal.append("question_revision", qid + "@1", revision)
                self.journal.append("question", qid, question)
                self.slice._persist_research({"threads": {tid: thread}, "questions": {qid: question},
                                             "questionRevisions": {qid + "@1": revision}, "answers": {}})
                result = {"question": question, "thread": thread}
            elif kind in {"temporal_fact", "relation"}:
                a = copy.deepcopy(draft["assertion"])
                if a["epistemicCategory"] == "research_hypothesis":
                    raise ValueError("hypothesis cannot be promoted as a factual relation")
                if not a["evidenceIds"]:
                    raise ValueError("canonical promotion requires scoped evidence")
                endpoints = [a["subject"]] + ([a["object"]["ref"]] if a["object"]["kind"] == "reference" else [])
                if any(o not in draft["objectRefs"] for o in endpoints):
                    raise ValueError("assertion endpoint outside proposal scope")
                if any(self.get_entity_snapshot(o["id"])["identityState"] != "resolved" for o in endpoints + draft["objectRefs"]):
                    raise ValueError("canonical fact requires resolved identities")
                # Unknown applicability remains unknown. A model's currentBasis is not evidence.
                if a["qualifiers"].get("currentBasis"):
                    raise ValueError("current-basis promotion requires the verified monitoring review path")
                a["verification"].update(state="supported", basis="source_bound", rationale=draft["rationale"],
                                         assessedOn=date(self.journal.clock()))
                a["recordedAt"] = date(self.journal.clock())
                a["origin"], a["provenance"] = trace["origin"], trace["provenance"]
                for eid in a["evidenceIds"]:
                    self.journal.append("evidence_use", eid + ":" + key(a), {"evidenceId": eid, "use": {
                        "target": {"id": a["id"], "revision": a["revision"], "kind": "assertion"},
                        "polarity": "supports", "scope": draft["rationale"]}})
                result = {"assertion": self.slice.seed_assertion(a)}
            else:
                raise ValueError("candidate sources/connections remain proposals; no autonomous activation")
            receipt = {"proposalId": proposal_id, "reviewer": reviewer, "state": "approved", "operation": "commit_proposal",
                       "result": result, "recordedAt": self.journal.clock()}
            self.journal.append("app_commit", proposal_id, receipt)
        self.approvals.consume(approval)
        return result

    def verify_candidate_change(self, change_id: str, evidence_id: str, reason: str, *, approval: ApprovalGrant | None,
                                proposal_id: str, question_ids=(), thread_ids=(), assertion_refs=()) -> JsonObject:
        proposal = self.get_proposal(proposal_id)
        context = {"changeId": change_id, "evidenceId": evidence_id, "reason": reason,
                   "questionIds": list(question_ids), "threadIds": list(thread_ids), "assertionRefs": list(assertion_refs)}
        reviewer = self.approvals.require(proposal, approval, operation="verify_candidate_change", context=context)
        if self.journal.get("app_commit", proposal_id):
            raise ApprovalRequired("proposal already committed")
        if proposal["kind"] not in {"temporal_fact", "relation"} or proposal["draft"]["assertion"] is None or proposal["evidenceIds"] != [evidence_id]:
            raise ValueError("review must bind proposed assertion and exact evidence")
        a = proposal["draft"]["assertion"]
        if assertion_refs != [{"id": a["id"], "revision": a["revision"]}]:
            raise ValueError("review assertion scope mismatch")
        saved = self._get("assertion", key(a))
        semantics = ("id", "revision", "subject", "predicate", "object", "qualifiers", "epistemicCategory",
                     "validFrom", "validTo", "intervalConvention", "supersedes", "revisionAction", "revisionReason")
        if digest({field: a[field] for field in semantics}) != digest({field: saved[field] for field in semantics}):
            raise ValueError("approved assertion semantic payload differs from the saved revision")
        with self.journal.atomic():
            signal = self.slice.verify_change(change_id, evidence_id, reason, question_ids=list(question_ids),
                                              thread_ids=list(thread_ids), assertion_refs=list(assertion_refs))
            self.journal.append("app_commit", proposal_id, {"proposalId": proposal_id, "operation": "verify_candidate_change",
                                "reviewer": reviewer, "state": "approved", "review": context, "result": {"signal": signal},
                                "recordedAt": self.journal.clock()})
        self.approvals.consume(approval)
        return signal

    def record_audit(self, record: JsonObject) -> JsonObject:
        return self.journal.append("app_audit", record["id"], record)

    def get_audit(self, run_id: str) -> JsonObject:
        return self._get("app_audit", run_id)
