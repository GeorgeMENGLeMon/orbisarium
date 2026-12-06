from __future__ import annotations

import copy
import hashlib
import json
import sqlite3
from pathlib import Path

from getinfo.research_slice.journal import Journal
from getinfo.research_slice.read import ReadModels
from getinfo.research_slice.service import SliceService
from getinfo.source_documents.repository import SourceDocumentRepository
from getinfo.storage.sqlite_capsule import init_sqlite
from getinfo.utils import utc_now


def open_slice(root: Path, dataset: str, *, clock=utc_now):
    """Explicit caller-selected local path; never uses the default runtime profile."""
    root = Path(root)
    db = init_sqlite(root / "data/slice.sqlite")
    conn = sqlite3.connect(db, timeout=10)
    conn.row_factory = sqlite3.Row
    journal = Journal(conn, dataset, clock)
    documents = SourceDocumentRepository(conn, object_root=root / "objects", dialect="sqlite")
    return SliceService(journal, documents)


def prepare_demo(service, path):
    original = json.loads(Path(path).read_text())
    bundle = copy.deepcopy(original)
    # Import only the starting state; the new supported revision must come from commands.
    bundle["assertions"].pop("fixture_affiliation_a@2")
    bundle["assertions"].pop("fixture_candidate_affiliation@2")
    pending = bundle["assertions"]["fixture_affiliation_b@1"]
    pending["verification"].update(state="candidate", rationale="Fictional appointment awaits exact-version local review")
    bundle["signals"] = {}
    bundle["questionRevisions"].pop("fixture_question_a@2")
    bundle["questionRevisions"].pop("fixture_question_reframed@1")
    bundle["questions"].pop("fixture_question_reframed")
    bundle["questions"]["fixture_question_a"].update(currentRevision=1, revisionIds=["fixture_question_a@1"], candidateAnswerRefs=[])
    bundle["answers"] = {}
    for evidence in bundle["evidence"].values():
        evidence["uses"] = [u for u in evidence["uses"]
                            if u["target"]["kind"] != "answer" and f'{u["target"]["id"]}@{u["target"]["revision"]}' in bundle["assertions"]]
    service.import_bundle(bundle)
    service.revise_question(original["questionRevisions"]["fixture_question_a@2"], criteria_clarification=True)
    service.reframe_question(original["questions"]["fixture_question_reframed"], original["questionRevisions"]["fixture_question_reframed@1"])
    service.record_answer(original["answers"]["fixture_answer_a@1"], evidence_uses=[
        {"evidenceId": evidence["id"], "use": use} for evidence in original["evidence"].values()
        for use in evidence["uses"] if use["target"]["kind"] == "answer"])
    service.track("fixture_person_a", allowed_urls=["https://example.invalid/local-read-slice/profile"],
                  reason="Explicit fictional monitoring acceptance case; no external capture")


def output_models(service, center, as_of):
    read = ReadModels(service)
    return {"datasetClass": service.journal.dataset, "contractVersion": "ui-read.v0.1",
            "EntitySnapshot": read.snapshot(center, as_of),
            "AssertionView": read.assertions(as_of),
            "TemporalFactView": [a for a in read.assertions(as_of) if a["epistemicCategory"] == "factual"],
            "EntityRelationView": read.relations(as_of, include_history=True),
            "SignalView": read.signals(),
            "ResearchQuestionView": [read.question(q["id"]) for q in service.journal.records("question")],
            "ResearchThreadView": [read.thread(t["id"]) for t in service.journal.records("thread")],
            "CandidateAnswerView": read.answers(), "EvidenceReference": read.evidence(),
            "QuestionRevision": service.journal.records("question_revision"),
            "provenanceRecords": {id_: r
                                  for id_, r in [(e.payload["key"], e.payload["record"]) for e in service.journal.repository.list_events(service.journal.id)
                                                 if e.event_type == "read_slice.source_record"]},
            "SearchResponse": read.search("ReAct", as_of),
            "LocalNeighborhood": read.neighborhood(center, as_of),
            "HistoryNeighborhood": read.neighborhood(center, as_of, include_history=True),
            "TrackedEntity": service.journal.records("tracked"),
            "MonitoringFlow": {"CaptureResult": service.journal.records("capture"),
                               "Observation": service.journal.records("observation"),
                               "CandidateChange": service.journal.records("candidate_change"),
                               "CandidateReview": service.journal.records("change_review"),
                               "AssertionRevision": service.journal.records("revision_link")}}


def validate_traceability(models):
    records = models["provenanceRecords"]
    count = 0
    def check(value):
        nonlocal count
        if isinstance(value, list):
            for item in value:
                check(item)
        elif isinstance(value, dict):
            if "record" in value and "path" in value:
                target = records[value["record"]]["fields"]
                for part in value["path"].lstrip("/").split("/") if value["path"] else []:
                    part = part.replace("~1", "/").replace("~0", "~")
                    target = target[int(part)] if isinstance(target, list) else target[part]
                count += 1
            else:
                for name, item in value.items():
                    if name != "provenanceRecords":
                        check(item)
    for record in records.values():
        digest = hashlib.sha256(json.dumps(record["fields"], sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        if record["sha256"] != digest:
            raise ValueError("source digest mismatch")
    assertions = {f'{a["id"]}@{a["revision"]}': a for a in models["AssertionView"]}
    answers = {f'{a["id"]}@{a["revision"]}': a for a in models["CandidateAnswerView"]}
    for evidence in models["EvidenceReference"]:
        for use in evidence["uses"]:
            table = answers if use["target"]["kind"] == "answer" else assertions
            target = table.get(f'{use["target"]["id"]}@{use["target"]["revision"]}')
            if not target or evidence["id"] not in target["evidenceIds"]:
                raise ValueError("evidence use has no exact target revision/attachment")
            if use["target"]["kind"] == "hypothesis" and target["epistemicCategory"] != "research_hypothesis":
                raise ValueError("hypothesis evidence category mismatch")
    check(models)
    return count


def run_demo(root: Path, fixtures: Path, *, clock=utc_now):
    root, fixtures = Path(root), Path(fixtures)
    real = open_slice(root / "grounded", "grounded", clock=clock)
    demo = open_slice(root / "synthetic", "synthetic", clock=clock)
    try:
        real.import_bundle(json.loads((fixtures / "grounded.json").read_text()))
        prepare_demo(demo, fixtures / "synthetic.json")
        before = ReadModels(demo).snapshot("fixture_person_a", clock())
        first = demo.capture("fixture_person_a", "before", "Fictional researcher: appointment not yet confirmed.")
        statement = "Fictional researcher currently holds the Example Team B appointment beginning in 2025."
        second = demo.capture("fixture_person_a", "after", statement)
        candidate = demo.compare(first["observationId"], second["observationId"], "affiliation_changed")
        evidence = demo.observation_evidence(second["observationId"], statement)
        signal = demo.verify_change(candidate["id"], evidence["id"], "Explicit reviewer confirms the fictional current-appointment statement at this source version",
                                    question_ids=["fixture_question_a"], thread_ids=["fixture_thread_a", "fixture_thread_b"],
                                    assertion_refs=[{"id": "fixture_affiliation_b", "revision": 1}])
        demo.revise_assertion("fixture_affiliation_b", "supersession", "Replace the pending claim with a source-bound fictional verification decision", signal_id=signal["id"])
        now = clock()
        return {"grounded": output_models(real, "fixture_concept_react", now),
                "demo": output_models(demo, "fixture_person_a", now), "beforeSnapshot": before}
    finally:
        real.journal.connection.close()
        demo.journal.connection.close()
