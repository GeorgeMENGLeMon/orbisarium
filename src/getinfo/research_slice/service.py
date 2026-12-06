from __future__ import annotations

import copy
import hashlib
import json

from getinfo.dossiers.models import DossierClaim, DossierEvidence, DossierQuestion, DossierStatus, ResearchDossier
from getinfo.research_slice.assertions import date, key, validate_assertion
from getinfo.source_documents.versioning import CapturedPage


def stable(prefix, *parts):
    return prefix + "_" + hashlib.sha256("\0".join(parts).encode()).hexdigest()[:24]


class SliceService:
    """Explicit local commands; capture/compare never write assertions."""

    def __init__(self, journal, documents):
        self.journal, self.documents = journal, documents

    def trace(self, record_id, fields):
        record = {"table": "read_slice_commands", "recordId": record_id, "fields": fields,
                  "sha256": hashlib.sha256(json.dumps(fields, sort_keys=True, ensure_ascii=False).encode()).hexdigest()}
        self.journal.append("source_record", record_id, record)
        return {"origin": "synthetic_contract_case" if self.journal.dataset == "synthetic" else "repository_derived",
                "provenance": {"/": [{"record": record_id, "path": ""}]}}

    def snapshot_seed(self, entity_id):
        value = self.journal.get("snapshot", entity_id)
        if value is None:
            raise ValueError("unknown typed object: " + entity_id)
        return value

    def import_bundle(self, bundle):
        if bundle["datasetClass"] != self.journal.dataset:
            raise ValueError("fixture dataset mismatch")
        for record in bundle["provenanceRecords"].values():
            digest = hashlib.sha256(json.dumps(record["fields"], sort_keys=True, ensure_ascii=False).encode()).hexdigest()
            if digest != record["sha256"]:
                raise ValueError("fixture source hash mismatch")
        with self.journal.atomic():
            for id_, record in bundle["provenanceRecords"].items():
                self.journal.append("source_record", id_, record)
            for id_, value in bundle["entities"].items():
                self.journal.append("snapshot", id_, value)
                # Work/Concept snapshots remain read projections, not new SQL entity classes.
                if value["ref"]["kind"] not in {"work", "concept", "document"}:
                    row = self.journal.connection.execute("SELECT display_name,entity_type FROM entities WHERE id=?", (id_,)).fetchone()
                    if row and (row[0] != value["displayName"] or row[1] != value["ref"]["kind"]):
                        raise ValueError("canonical identity conflict")
                    self.journal.connection.execute(
                        "INSERT OR IGNORE INTO entities(id,entity_type,display_name,canonical_url,status,raw_json,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",
                        (id_, value["ref"]["kind"], value["displayName"], value["canonicalUrl"], value["identityState"],
                         json.dumps({"datasetClass": bundle["datasetClass"]}), self.journal.clock(), self.journal.clock()),
                    )
            for value in bundle["evidence"].values():
                self.journal.append("evidence", value["id"], value)
            for value in sorted(bundle["assertions"].values(), key=lambda a: (a["id"], a["revision"])):
                self.seed_assertion(value)
            for value in bundle["signals"].values():
                self.journal.append("signal", value["id"], value)
            for value in bundle["questionRevisions"].values():
                self.journal.append("question_revision", f'{value["questionId"]}@{value["revision"]}', value)
            for kind, field in (("thread", "threads"), ("question", "questions"), ("answer", "answers")):
                for id_, value in bundle[field].items():
                    self.journal.append(kind, id_, value)
            self._persist_research(bundle)
            # Index explanations/source snippets only, not a precomputed ranked response.
            for search in bundle["searches"][:1]:
                for group in ("related", "mentioned_in"):
                    for item in search["groups"][group]["items"]:
                        self.journal.append("search_entry", item["id"], item)

    def _persist_research(self, bundle):
        repo, now = self.journal.repository, self.journal.clock()
        for value in bundle["threads"].values():
            if not repo.get_by_slug(value["id"]):
                repo.create(ResearchDossier(
                    value["id"], value["id"], value["title"], value["scope"], DossierStatus.INVESTIGATING,
                    "prototype", "p2", "private", None, 1, now, now,
                    {"datasetClass": self.journal.dataset, "uiReadModel": value},
                ))
        for value in bundle["questions"].values():
            owner = value["threadIds"][0]
            if not any(q.id == value["id"] for q in repo.list_questions(owner)):
                rev = bundle["questionRevisions"][f'{value["id"]}@{value["currentRevision"]}']
                repo.add_question(DossierQuestion(
                    value["id"], owner, None, rev["text"], value["status"], "p2", 0, None, (),
                    value["currentRevision"], now, now, {"uiReadModel": value},
                ))
        for value in bundle["answers"].values():
            question = bundle["questions"][value["question"]["id"]]
            owner = question["threadIds"][0]
            for eid in value["evidenceIds"]:
                if not repo.get_evidence_by_key(owner, eid, "answer_context"):
                    repo.add_evidence(DossierEvidence(
                        stable("slice_evidence", owner, eid), owner, eid, "source_reference", "answer", value["id"],
                        None, None, "answer_context", "candidate_answer", 0, "private", 0, now,
                        {"uiReadModel": bundle["evidence"][eid]},
                    ))
            if not any(c.id == value["id"] for c in repo.list_claims(owner)):
                repo.add_claim(DossierClaim(
                    value["id"], owner, question["id"], value["text"], "candidate_answer", value["state"], 0,
                    tuple(value["evidenceIds"]), (), value["revision"], now, now, {"uiReadModel": value},
                ))

    def seed_assertion(self, value):
        """Trusted fixture/import boundary only, not a monitoring or network command."""
        value = copy.deepcopy(value)
        old = self.journal.get("assertion", key(value))
        if old and value["recordedAt"] is None:
            value["recordedAt"] = old["recordedAt"]
        if old:
            return self.journal.append("assertion", key(value), value)
        validate_assertion(value)
        if self.snapshot_seed(value["subject"]["id"])["ref"] != value["subject"]:
            raise ValueError("assertion typed object mismatch")
        if value["object"]["kind"] == "reference":
            if self.snapshot_seed(value["object"]["ref"]["id"])["ref"] != value["object"]["ref"]:
                raise ValueError("assertion typed object mismatch")
        if value["verification"]["basis"] == "catalogue_assignment" and (
                value["epistemicCategory"] != "semantic" or value["predicate"] not in {"topic_overlap", "recommended_reading"}):
            raise ValueError("catalogue assignment cannot establish factual relations")
        prior = [a for a in self.journal.records("assertion") if a["id"] == value["id"]]
        if value["revision"] != len(prior) + 1:
            raise ValueError("assertion revision must be contiguous")
        if prior and (value["supersedes"] != {"id": prior[-1]["id"], "revision": prior[-1]["revision"]}
                      or value["subject"] != prior[-1]["subject"] or value["epistemicCategory"] != prior[-1]["epistemicCategory"]):
            raise ValueError("invalid supersession/category change")
        for eid in value["evidenceIds"]:
            if not self.journal.get("evidence", eid):
                raise ValueError("assertion evidence missing")
        if value["verification"]["state"] == "supported" and value["epistemicCategory"] == "factual" and not value["evidenceIds"]:
            raise ValueError("supported fact needs scoped evidence")
        value["recordedAt"] = value["recordedAt"] or date(self.journal.clock())
        return self.journal.append("assertion", key(value), value)

    def track(self, target, *, allowed_urls, reason):
        obj = self.snapshot_seed(target)
        if obj["identityState"] != "resolved" or not allowed_urls or not reason.strip():
            raise ValueError("resolved identity, channel and reason required")
        value = {"id": "track_" + target, "target": obj["ref"], "state": "active", "reason": reason,
                 "allowedChannelUrls": allowed_urls, "threadIds": [], "questionIds": [], "budget": {"maxAttempts": 2, "period": "local_slice"},
                 **self.trace("local_tracking:" + target, {"target": obj["ref"], "allowedUrls": allowed_urls, "reason": reason})}
        return self.journal.append("tracked", target, value)

    def capture(self, target, request_id, text):
        tracked = self.journal.get("tracked", target)
        if not tracked or tracked["state"] != "active":
            raise ValueError("target is not tracked")
        id_ = stable("capture", target, request_id)
        digest = hashlib.sha256(text.encode()).hexdigest()
        old = self.journal.get("capture", id_)
        if old:
            if old["inputHash"] != digest:
                raise ValueError("immutable capture request conflict")
            return old
        if sum(c["target"] == tracked["target"] for c in self.journal.records("capture")) >= tracked["budget"]["maxAttempts"]:
            raise ValueError("local capture attempt budget exhausted")
        usable = bool(text.strip()) and not any(s in text.lower() for s in ("sign in to continue", "verify you are human", "captcha"))
        with self.journal.atomic():
            trace = self.trace("local_capture:" + id_, {"target": tracked["target"], "requestId": request_id,
                                                        "inputHash": digest, "text": text, "channelUrl": tracked["allowedChannelUrls"][0]})
            observation = None
            if usable:
                version = self.documents.store_capture(CapturedPage.from_text(
                    source_url=tracked["allowedChannelUrls"][0], title="Deterministic local input",
                    text=text, content_type="text/plain", privacy_scope="public", rights_basis="local_fixture",
                    capture_method="deterministic_local", author=None, publisher=None,
                    captured_at=self.journal.clock(), raw={"datasetClass": self.journal.dataset},
                ))
                observation = {"id": stable("observation", id_, version.id), "captureId": id_, "target": tracked["target"],
                               "documentId": version.document_id, "versionId": version.id, "contentHash": version.content_sha256,
                               "observedAt": date(self.journal.clock()), **trace}
            value = {"id": id_, "target": tracked["target"], "state": "success" if usable else "failed",
                     "detail": "Local fixture content accepted" if usable else "Blank or challenge content rejected",
                     "inputHash": digest, "observationId": observation["id"] if observation else None,
                     **trace}
            self.journal.append("capture", id_, value)
            if observation:
                self.journal.append("observation", observation["id"], observation)
        return value

    def compare(self, before_id, after_id, meaning):
        a, b = self.journal.get("observation", before_id), self.journal.get("observation", after_id)
        if not a or not b or a["target"] != b["target"] or a["documentId"] != b["documentId"]:
            raise ValueError("comparable observations required")
        if not meaning.strip():
            raise ValueError("candidate meaning required")
        ids = [o["id"] for o in self.journal.records("observation")]
        if ids.index(before_id) > ids.index(after_id):
            raise ValueError("ordered observations required")
        if self.documents.diff(a["versionId"], b["versionId"]).unchanged:
            return None
        value = {"id": stable("change", before_id, after_id, meaning), "target": a["target"], "meaning": meaning,
                 "state": "unresolved", "beforeObservationId": before_id, "afterObservationId": after_id,
                 "reason": "Source content changed; domain fact awaits explicit scoped review",
                 **self.trace("local_comparison:" + before_id + ":" + after_id + ":" + meaning,
                              {"before": a, "after": b, "meaning": meaning})}
        return self.journal.append("candidate_change", value["id"], value)

    def observation_evidence(self, observation_id, quote):
        obs = self.journal.get("observation", observation_id)
        if not obs:
            raise ValueError("unknown observation")
        text = self.documents.read_original_bytes(obs["versionId"]).decode()
        if not quote.strip() or quote not in text:
            raise ValueError("quote absent from source version")
        self.documents.store_clean_representation(document_id=obs["documentId"], original_version_id=obs["versionId"], cleaner_version="read-slice-1", markdown=text)
        anchors = self.documents.list_anchors(obs["versionId"])
        value = {"id": stable("evidence", obs["versionId"], quote), "source": {
                    "kind": "document_version", "documentId": obs["documentId"], "versionId": obs["versionId"],
                    "contentHash": obs["contentHash"], "anchorId": anchors[0].id if len(anchors) == 1 else None},
                 "quote": quote, "scope": "Reviewer-selected statement from the exact local input version", "uses": [],
                 "limitations": ["Fictional local scenario, not real-world evidence"] if self.journal.dataset == "synthetic" else ["Source-bound only; no independent corroboration"],
                 "origin": obs["origin"], "provenance": obs["provenance"]}
        return self.journal.append("evidence", value["id"], value)

    def verify_change(self, change_id, evidence_id, reason, *, question_ids, thread_ids, assertion_refs=None):
        assertion_refs = assertion_refs or []
        change = self.journal.get("candidate_change", change_id)
        evidence = self.journal.get("evidence", evidence_id)
        if not change or not evidence or not reason.strip():
            raise ValueError("candidate, evidence and review reason required")
        obs = self.journal.get("observation", change["afterObservationId"])
        if evidence["source"].get("versionId") != obs["versionId"] or evidence["source"].get("contentHash") != obs["contentHash"]:
            raise ValueError("review evidence does not match source version")
        for kind, ids in (("question", question_ids), ("thread", thread_ids)):
            if any(not self.journal.get(kind, id_) for id_ in ids):
                raise ValueError("research linkage missing")
        for ref in assertion_refs:
            assertion = self.journal.get("assertion", key(ref))
            if not assertion or assertion["subject"] != change["target"]:
                raise ValueError("review assertion scope mismatch")
        id_ = stable("signal", change_id)
        old = self.journal.get("signal", id_)
        if old:
            decision = self.journal.get("change_review", change_id)
            if decision["reason"] != reason or decision["assertionRefs"] != assertion_refs or old["evidenceIds"] != [evidence_id] or old["questionIds"] != question_ids or old["threadIds"] != thread_ids:
                raise ValueError("immutable review conflict")
            return old
        value = {"id": id_, "title": "Verified local change: " + change["meaning"], "signalType": change["meaning"],
                 "state": "supported", "involvedObjects": [{"object": change["target"], "role": "subject_of_change"}],
                 "occurredAt": None, "publishedAt": None, "observedAt": obs["observedAt"], "recordedAt": date(self.journal.clock()),
                 "timeBasis": "observed", "sourceUrl": self.documents.get_original(obs["versionId"]).source_url,
                 "documentId": obs["documentId"], "documentVersionId": obs["versionId"],
                 "threadIds": thread_ids, "questionIds": question_ids, "evidenceIds": [evidence_id],
                 "interpretationState": "unavailable", "gaps": [{"code": "local_demo", "detail": "Explicit fictional review, not autonomous verification"}] if self.journal.dataset == "synthetic" else [],
                 "origin": obs["origin"], "provenance": obs["provenance"]}
        with self.journal.atomic():
            trace = self.trace("local_review:" + change_id, {"changeId": change_id, "evidenceId": evidence_id,
                                                            "reason": reason, "questionIds": question_ids, "threadIds": thread_ids, "assertionRefs": assertion_refs})
            value["provenance"]["/verification"] = trace["provenance"]["/"]
            self.journal.append("change_review", change_id, {"id": change_id, "state": "supported", "reason": reason, "signalId": id_, "assertionRefs": assertion_refs, **trace})
            self.journal.append("signal", id_, value)
        return value

    def revise_assertion(self, assertion_id, action, reason, *, signal_id):
        signal = self.journal.get("signal", signal_id) if signal_id else None
        if not signal or signal["state"] != "supported":
            raise ValueError("assertion revision requires verified Signal")
        review = next((r for r in self.journal.records("change_review") if r["signalId"] == signal_id), None)
        if not review:
            raise ValueError("assertion revision requires explicit monitoring review")
        existing = self.journal.get("revision_link", signal_id + ":" + assertion_id)
        if existing:
            result = self.journal.get("assertion", key(existing["assertion"]))
            if result["revisionAction"] != action or result["revisionReason"] != reason:
                raise ValueError("immutable revision request conflict")
            return result
        prior = [a for a in self.journal.records("assertion") if a["id"] == assertion_id]
        if not prior or prior[-1]["subject"] not in [i["object"] for i in signal["involvedObjects"]]:
            raise ValueError("Signal/Assertion target mismatch")
        old = prior[-1]
        if {"id": old["id"], "revision": old["revision"]} not in review["assertionRefs"]:
            raise ValueError("verified Signal lacks approval for this assertion scope/revision")
        value = copy.deepcopy(old)
        value.update(revision=old["revision"] + 1, supersedes={"id": old["id"], "revision": old["revision"]},
                     revisionAction=action, revisionReason=reason, evidenceIds=signal["evidenceIds"],
                     observedAt=signal["observedAt"], publishedAt=signal["publishedAt"], recordedAt=date(self.journal.clock()))
        value["verification"].update(state="supported", rationale=reason, assessedOn=date(self.journal.clock()))
        with self.journal.atomic():
            trace = self.trace("local_revision:" + signal_id + ":" + assertion_id,
                               {"signalId": signal_id, "assertionId": assertion_id, "action": action, "reason": reason})
            for field in ("revision", "supersedes", "revisionAction", "revisionReason", "verification", "evidenceIds", "recordedAt", "observedAt"):
                value["provenance"]["/" + field] = trace["provenance"]["/"]
            for eid in value["evidenceIds"]:
                use = {"target": {"id": value["id"], "revision": value["revision"],
                                  "kind": "hypothesis" if value["epistemicCategory"] == "research_hypothesis" else "assertion"},
                       "polarity": "supports", "scope": reason}
                self.journal.append("evidence_use", eid + ":" + key(value), {"evidenceId": eid, "use": use})
            result = self.seed_assertion(value)
            self.journal.append("revision_link", signal_id + ":" + assertion_id,
                                {"assertion": {"id": result["id"], "revision": result["revision"]}, "signalId": signal_id})
        return result

    def revise_question(self, value, *, criteria_clarification=False):
        value = copy.deepcopy(value)
        old = [r for r in self.journal.records("question_revision") if r["questionId"] == value["questionId"]]
        existing = self.journal.get("question_revision", f'{value["questionId"]}@{value["revision"]}')
        if existing:
            value["recordedAt"] = value["recordedAt"] or existing["recordedAt"]
            return self.journal.append("question_revision", f'{value["questionId"]}@{value["revision"]}', value)
        if not old or value["revision"] != old[-1]["revision"] + 1 or value["supersedesRevision"] != old[-1]["revision"]:
            raise ValueError("question revision must preserve stable ID and prior revision")
        if value["scope"]["target"] != old[-1]["scope"]["target"] or (
                value["scope"]["answerCriteria"] != old[-1]["scope"]["answerCriteria"] and not criteria_clarification):
            raise ValueError("changed inquiry target requires reframed question")
        q = self.journal.get("question", value["questionId"])
        value["recordedAt"] = value["recordedAt"] or date(self.journal.clock())
        with self.journal.atomic():
            self.journal.append("question_revision", f'{value["questionId"]}@{value["revision"]}', value)
            self.journal.connection.execute(
                "UPDATE dossier_questions SET question_text=?,version=?,updated_at=? WHERE id=?",
                (value["text"], value["revision"], self.journal.clock(), q["id"]),
            )
        return value

    def reframe_question(self, view, revision):
        revision = copy.deepcopy(revision)
        if revision["revision"] != 1 or not view["reframes"] or view["id"] != revision["questionId"]:
            raise ValueError("new reframed question identity and explicit link required")
        for link in view["reframes"]:
            if link["questionId"] == view["id"] or not self.journal.get("question", link["questionId"]):
                raise ValueError("reframe must reference an existing different question")
        with self.journal.atomic():
            existing = self.journal.get("question_revision", f'{view["id"]}@1')
            revision["recordedAt"] = revision["recordedAt"] or (existing["recordedAt"] if existing else date(self.journal.clock()))
            self.journal.append("question_revision", f'{view["id"]}@1', revision)
            self.journal.append("question", view["id"], view)
            self._persist_research({"threads": {}, "questions": {view["id"]: view},
                                    "questionRevisions": {f'{view["id"]}@1': revision}, "answers": {}})
        return view

    def record_answer(self, value, *, evidence_uses=()):
        q = self.journal.get("question", value["question"]["id"])
        if not q or not self.journal.get("question_revision", key(value["question"])):
            raise ValueError("candidate answer requires an existing question revision")
        for eid in value["evidenceIds"]:
            if not self.journal.get("evidence", eid):
                raise ValueError("answer evidence missing")
        for ref in value["assertionRefs"]:
            if not self.journal.get("assertion", key(ref)):
                raise ValueError("answer assertion missing")
        expected_target = {"id": value["id"], "revision": value["revision"], "kind": "answer"}
        for item in evidence_uses:
            if item["evidenceId"] not in value["evidenceIds"] or item["use"]["target"] != expected_target:
                raise ValueError("answer evidence scope mismatch")
            if item["use"]["polarity"] not in {"supports", "contradicts", "qualifies"} or not item["use"]["scope"].strip():
                raise ValueError("explicit evidence polarity and scope required")
        with self.journal.atomic():
            self.journal.append("answer", key(value), value)
            for item in evidence_uses:
                self.journal.append("evidence_use", item["evidenceId"] + ":" + key(value), item)
            self._persist_research({"threads": {}, "questions": {q["id"]: q}, "questionRevisions": {},
                                    "answers": {key(value): value},
                                    "evidence": {e["id"]: e for e in self.journal.records("evidence")}})
        return value
