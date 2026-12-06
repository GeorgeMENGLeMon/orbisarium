"""Offline contract examples. Reads the prior audited export and repository docs only."""
from __future__ import annotations

import hashlib
import json
from collections import deque
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
PREPARED_ON = "2026-10-05"
CONTRACT = "ui-read.v0.1"
PRIMARY_KEY = "external_primary:arxiv:2210.03629v3"
METHOD_ID = "fixture_concept_react"
PAPER_ID = "fixture_work_arxiv_2210_03629"


def digest(fields):
    return hashlib.sha256(json.dumps(fields, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def pointer(record, path, transform=None):
    result = {"record": record, "path": path}
    if transform:
        result["transform"] = transform
    return result


def date(value, precision="day"):
    return {"value": value, "precision": precision} if value else None


def ref(id_, kind):
    return {"id": id_, "kind": kind}


def revision(id_, number=1):
    return {"id": id_, "revision": number}


def verification(state, basis, reason):
    return {"state": state, "basis": basis, "rationale": reason,
            "assessedOn": date(PREPARED_ON), "independentCorroboration": "not_assessed"}


def trace(origin, provenance):
    return {"origin": origin, "provenance": provenance}


def empty_bundle(dataset_class, observed_on):
    return {"contractVersion": CONTRACT, "preparedOn": PREPARED_ON,
            "datasetClass": dataset_class, "basisObservedOn": observed_on,
            **{key: {} for key in ("entities", "trackedEntities", "assertions", "temporalFacts",
                                  "relations", "signals", "evidence", "questionRevisions",
                                  "answers", "questions", "threads", "provenanceRecords")},
            "searches": [], "neighborhoods": [], "monitoringCases": [], "scenarios": []}


def snapshot(object_ref, name, url, origin, provenance):
    return {"ref": object_ref, "displayName": name, "aliases": [], "canonicalUrl": url,
            "identityState": "candidate", "asOf": date(PREPARED_ON), "freshness": "unknown", "tracking": "unknown",
            "portrait": None, "workMetadata": None, "currentFactRefs": [],
            "historyAvailable": False, "researchDirectionRefs": [], "recommendedWorkRefs": [],
            "sourceChannels": [], "directory": None, "gaps": [], **trace(origin, provenance)}


def assertion(id_, subject, predicate, obj, category, status, basis, reason, origin, provenance):
    return {"id": id_, "revision": 1, "subject": subject, "predicate": predicate,
            "object": {"kind": "reference", "ref": obj}, "qualifiers": {},
            "epistemicCategory": category, "validFrom": None, "validTo": None,
            "intervalConvention": "not_applicable", "publishedAt": None,
            "observedAt": None, "recordedAt": None, "evidenceIds": [],
            "verification": verification(status, basis, reason), "supersedes": None,
            "revisionAction": "assertion", "revisionReason": None,
            "asOf": date(PREPARED_ON), "freshness": "unknown", **trace(origin, provenance)}


def put_assertion(bundle, value, relation_label=None, explanation=None):
    key = f'{value["id"]}@{value["revision"]}'
    bundle["assertions"][key] = value
    if value["epistemicCategory"] == "factual":
        bundle["temporalFacts"][key] = value.copy()
    if relation_label is not None:
        relation_id = f'relation_{value["id"]}_r{value["revision"]}'
        bundle["relations"][relation_id] = {
            "id": relation_id, "assertion": revision(value["id"], value["revision"]),
            "from": value["subject"], "to": value["object"]["ref"],
            "meaning": value["predicate"], "label": relation_label,
            "epistemicCategory": value["epistemicCategory"], "verification": value["verification"],
            "explanation": explanation or value["verification"]["rationale"],
            "evidenceIds": value["evidenceIds"], **trace(value["origin"], value["provenance"])}
        return relation_id
    return None


def add_record(bundle, key, table, record_id, fields):
    bundle["provenanceRecords"][key] = {"table": table, "recordId": record_id,
                                        "fields": fields, "sha256": digest(fields)}


def repository_excerpt(bundle, path, section, stop):
    text = (ROOT / path).read_text()
    start = text.index(section)
    end = text.index(stop, start)
    content = text[start:end].strip()
    key = "repository:" + path + "#" + section.strip("# \n").lower().replace(" ", "-")
    fields = {"path": path, "section": section.strip(), "text": content,
              "startLine": text[:start].count("\n") + 1,
              "endLine": text[:end].count("\n"),
              "fileSha256": hashlib.sha256(text.encode()).hexdigest()}
    add_record(bundle, key, "repository_document", path, fields)
    return key, fields


def neighborhood(bundle, case_id, center, nodes, relation_ids, max_hops, candidates, history=False, hypotheses=False):
    edges = [bundle["relations"][r] for r in relation_ids]
    distances = {center: 0}
    queue = deque([center])
    while queue:
        current = queue.popleft()
        for edge in edges:
            endpoints = [edge["from"]["id"], edge["to"]["id"]]
            if current not in endpoints:
                continue
            other = endpoints[1] if endpoints[0] == current else endpoints[0]
            if other not in distances:
                distances[other] = distances[current] + 1
                queue.append(other)
    projected = []
    for node in nodes:
        kind = bundle["entities"][node]["ref"]["kind"]
        group = "core" if node == center or kind == "work" else "context"
        if history and node != center:
            group = "history"
        contexts = []
        for edge in edges:
            if node not in (edge["from"]["id"], edge["to"]["id"]):
                continue
            claim = bundle["assertions"][f'{edge["assertion"]["id"]}@{edge["assertion"]["revision"]}']
            temporal = ("historical" if claim["freshness"] == "historical" else
                        "current" if claim["qualifiers"].get("currentBasis") else
                        "atemporal" if claim["intervalConvention"] == "not_applicable" else "unknown")
            contexts.append({"relationId": edge["id"], "assertion": edge["assertion"],
                             "evidenceIds": edge["evidenceIds"], "verification": edge["verification"],
                             "temporalStatus": temporal})
        projected.append({"object": bundle["entities"][node]["ref"], "primaryGroup": group,
                          "memberships": [group], "hopCount": distances[node],
                          "relationContext": contexts,
                          "inclusionReason": "Selected center" if node == center else
                          "Explicit catalogue/contract view; see linked assertion basis and state"})
    return {"contractVersion": CONTRACT, "id": case_id,
            "center": bundle["entities"][center]["ref"],
            "query": {"maxHops": max_hops, "nodeLimit": len(nodes),
                      "includeIdentityCandidates": candidates, "includeHistory": history,
                      "includeHypotheses": hypotheses, "includeMentions": False},
            "nodes": projected, "relationIds": relation_ids,
            "excluded": [{"reason": "Pure mentions / unresolved identity / unsupported inference excluded by query", "count": None}],
            "truncated": bool(candidates and len(nodes) > 1), "cursor": None, "issues": []}


def build_grounded(base):
    out = empty_bundle("grounded", base["observedOn"])
    out["provenanceRecords"] = json.loads(json.dumps(base["provenanceRecords"]))
    for entity in base["entities"].values():
        id_ = entity["id"]
        sources = entity["provenance"]
        p = {"/ref/id": sources["id"], "/displayName": sources["name"],
             "/ref/kind": sources["kind"], "/canonicalUrl": sources["canonicalUrl"],
             "/identityState": [pointer("entities:" + id_, "/status")],
             "/directory": sources["directoryFields"],
             "/sourceChannels": sources["directoryFields"]}
        e = snapshot(ref(id_, entity["kind"]), entity["name"], entity["canonicalUrl"], "repository_snapshot", p)
        e["sourceChannels"] = [{"type": c["type"], "url": c["url"],
                                "captureStatus": "unverified", "lastSuccess": None}
                               for c in entity["channels"]]
        e["researchDirectionRefs"] = [ref(c, "concept") for c in entity["conceptIds"]]
        e["recommendedWorkRefs"] = [ref(w, "work") for w in entity["recommendedWorkIds"]]
        d = entity["directory"]
        e["directory"] = {"rationale": entity["whyTracked"], "checkedOn": date(d["checkedOn"]),
                          "reviewStatus": d["reviewStatus"], "missingChannels": d["missingChannels"],
                          "questions": d["questions"]}
        e["gaps"] = [{"code": key, "detail": "No grounded local field; not filled from Make demo"}
                     for key in entity["missing"]]
        e["gaps"].append({"code": "tracking_state_unknown", "detail": "Directory inclusion is not a proven active subscription"})
        out["entities"][id_] = e
    for key, concept in base["concepts"].items():
        out["entities"][key] = snapshot(ref(key, "concept"), concept["name"], None,
                                       "repository_derived", {"/displayName": concept["provenance"]})
        out["entities"][key]["identityState"] = "resolved"  # Stable catalogue label, not a merged semantic ontology.
        out["entities"][key]["gaps"] = [{"code": "catalogue_topic_only", "detail": "No independent method definition or automatic synonym merge"}]
    for key, work in base["works"].items():
        e = snapshot(ref(key, "work"), work["name"], work["url"], "repository_derived",
                     {"/displayName": work["provenance"], "/canonicalUrl": work["provenance"]})
        e["workMetadata"] = {"workType": work["workType"], "authorNames": None, "publishedAt": None, "publicationDateBasis": None}
        e["gaps"] = [{"code": "recommended_resource_not_proven_authorship", "detail": "May be a publication index rather than one paper"}]
        out["entities"][key] = e
    relation_mapping = {}
    for key, edge in base["relationships"].items():
        meaning = "topic_overlap" if edge["basis"] == "directory_topic" else "recommended_reading"
        value = assertion(key, out["entities"][edge["fromId"]]["ref"], meaning,
                          out["entities"][edge["toId"]]["ref"], "semantic", "supported", "catalogue_assignment",
                          "Only the recorded directory assignment is supported; no authorship or mechanism equivalence inferred",
                          "repository_derived", {"/subject": edge["provenance"], "/object": edge["provenance"]})
        relation_mapping[key] = put_assertion(out, value, edge["label"])
    for event in base["events"].values():
        out["signals"][event["id"]] = {
            "id": event["id"], "title": event["title"], "signalType": "imported_reading_record",
            "state": "source_bound", "involvedObjects": [{"object": ref(e["id"], e["kind"]), "role": e["role"]}
                                                          for e in event["entities"]],
            "occurredAt": None, "publishedAt": date(event["publishedAt"], "timestamp"),
            "observedAt": date(event["capturedAt"], "timestamp"), "recordedAt": None,
            "timeBasis": "published" if event["publishedAt"] else "observed",
            "sourceUrl": event["url"], "documentId": event["documentId"], "documentVersionId": event["versionId"],
            "threadIds": [], "questionIds": [], "evidenceIds": [], "interpretationState": "unavailable",
            "gaps": [{"code": "not_change_verified", "detail": "Stored reading record, not a verified domain change"}]
                    + [{"code": "extraction_warning", "detail": x} for x in event["auditWarnings"]],
            **trace("repository_snapshot", {
                "/id": event["provenance"]["id"], "/title": event["provenance"]["title"],
                "/sourceUrl": event["provenance"]["url"], "/documentId": event["provenance"]["documentId"],
                "/documentVersionId": event["provenance"]["versionId"],
                "/publishedAt": [dict(r, transform="timestamp_date") for r in event["provenance"]["publishedAt"]],
                "/observedAt": [dict(r, transform="timestamp_date") for r in event["provenance"]["capturedAt"]],
                "/involvedObjects": [dict(r, transform="typed_event_roles") for r in event["provenance"]["entities"]]})}
    for graph in base["scenarios"]["graphs"]:
        if graph["id"] == "graph-dense":
            continue
        out["neighborhoods"].append(neighborhood(out, graph["id"] + "-catalogue", graph["rootId"],
                                                graph["nodeIds"], [relation_mapping[r] for r in graph["relationshipIds"]],
                                                graph["maxHops"], True))
    strict = neighborhood(out, "graph-strict-default", "atlas_person_tri_dao", ["atlas_person_tri_dao"], [], 1, False)
    strict["issues"] = [{"code": "candidate_directory", "detail": "Selected identity is still candidate; neighbors require explicit candidate browsing"}]
    out["neighborhoods"].insert(0, strict)
    add_react(out)
    out["scenarios"] = [
        {"id": case["id"], "refs": [out["entities"][case["entityId"]]["ref"]],
         "purpose": case["meaning"], "limitation": "Directory density, not career completeness"}
        for case in base["scenarios"]["people"]]
    out["scenarios"] += [
        {"id": "lab-team", "refs": [out["entities"]["atlas_uni_eth_spcl"]["ref"]],
         "purpose": "Specific university research group, not its parent university", "limitation": "No sourced member graph"},
        {"id": "reader-timeline", "refs": [ref(i, "signal") for i in base["scenarios"]["timeline"]["archiveEventIds"]],
         "purpose": "Unshifted archive chronology; use prior Reader companion for local bodies", "limitation": "No current-day signal fabricated"},
        {"id": "same-name-pair", "refs": [], "purpose": "Identity collision test", "limitation": base["scenarios"]["sameNamePair"]["reason"]},
        {"id": "historical-affiliation", "refs": [], "purpose": "History view", "limitation": "No real temporal claims; use separately labeled fictional fixture"}]
    return out


def add_react(out):
    # Bounded manual primary-source reading, not a fetch receipt or stored runtime version.
    primary = {"url": "https://arxiv.org/abs/2210.03629", "versionLabel": "arXiv:2210.03629v3",
               "checkedOn": PREPARED_ON, "title": "ReAct: Synergizing Reasoning and Acting in Language Models",
               "methodName": "ReAct", "submittedOn": "2022-10-06", "revisedOn": "2023-03-10",
               "authorNames": ["Shunyu Yao", "Jeffrey Zhao", "Dian Yu", "Nan Du", "Izhak Shafran", "Karthik Narasimhan", "Yuan Cao"],
               "quote": "generate both reasoning traces", "scope": "Metadata and abstract method naming only; no benchmark validation"}
    add_record(out, PRIMARY_KEY, "external_primary_source", primary["versionLabel"], primary)
    index_key, index = repository_excerpt(out, "docs/research/sources.md", "### react\n", "### tree-of-thoughts")
    guide_key, guide = repository_excerpt(out, "docs/research/topics/research-agents.md", "## CoALA and ReAct\n", "## Branching and Debate")
    concept = snapshot(ref(METHOD_ID, "concept"), "ReAct", None, "external_primary_source",
                       {"/displayName": [pointer(PRIMARY_KEY, "/methodName")]})
    concept["identityState"] = "resolved"
    concept["gaps"] = [{"code": "fixture_only", "detail": "Sourced concept fixture, not imported into runtime"}]
    paper = snapshot(ref(PAPER_ID, "work"), primary["title"], primary["url"], "external_primary_source",
                     {"/displayName": [pointer(PRIMARY_KEY, "/title")], "/canonicalUrl": [pointer(PRIMARY_KEY, "/url")],
                      "/workMetadata/authorNames": [pointer(PRIMARY_KEY, "/authorNames")],
                      "/workMetadata/publishedAt": [pointer(PRIMARY_KEY, "/submittedOn", "day_date")]})
    paper["identityState"] = "resolved"
    paper["workMetadata"] = {"workType": "paper", "authorNames": primary["authorNames"],
                             "publishedAt": date(primary["submittedOn"]), "publicationDateBasis": "arxiv_first_submission_not_conference_publication"}
    paper["gaps"] = [{"code": "authors_not_identity_resolved", "detail": "Literal author names; no automatic binding to registry people"}]
    out["entities"][METHOD_ID] = concept
    out["entities"][PAPER_ID] = paper
    evidence_id = "fixture_evidence_react_method"
    fact_id = "fixture_assertion_react_describes_method"
    out["evidence"][evidence_id] = {
        "id": evidence_id, "source": {"kind": "external_source", "url": primary["url"],
                                       "checkedOn": date(PREPARED_ON), "versionLabel": primary["versionLabel"],
                                       "locator": "Abstract: method naming and reasoning/action description"},
        "quote": primary["quote"], "scope": primary["scope"],
        "uses": [{"target": {**revision(fact_id), "kind": "assertion"}, "polarity": "supports", "scope": primary["scope"]}],
        "limitations": ["Not a captured V2 source-document version", "No independent replication or author identity resolution"],
        **trace("external_primary_source", {"/quote": [pointer(PRIMARY_KEY, "/quote")], "/source/url": [pointer(PRIMARY_KEY, "/url")]})}
    fact = assertion(fact_id, paper["ref"], "describes_method", concept["ref"], "factual", "supported", "source_bound",
                     primary["scope"], "external_primary_source",
                     {"/predicate": [pointer(PRIMARY_KEY, "/methodName", "primary_abstract_method_binding")]})
    fact.update(evidenceIds=[evidence_id], publishedAt=date(primary["submittedOn"]), observedAt=date(PREPARED_ON))
    fact["qualifiers"]["sourcePublicationDateBasis"] = "arxiv_first_submission"
    put_assertion(out, fact, "Describes method")
    for suffix, key, fields in (("index", index_key, index), ("guide", guide_key, guide)):
        id_ = "fixture_document_react_" + suffix
        out["entities"][id_] = snapshot(ref(id_, "document"), fields["path"], None, "repository_derived",
                                        {"/displayName": [pointer(key, "/path")]})
        out["entities"][id_]["identityState"] = "resolved"
    def result(id_, group, object_ref, label, reason, field, kind, tier, sources, action, snippet=None):
        return {"id": id_, "group": group, "object": object_ref, "label": label,
                "matchReason": reason, "matchedField": field, "matchKind": kind, "rankTier": tier,
                "sourceRefs": sources, "snippet": snippet, "action": action,
                **trace("repository_derived", {"/matchReason": sources})}
    def action(kind, obj, href=None):
        return {"type": kind, "target": obj, "href": href}
    people = out["entities"]["person_shunyu_yao"]
    agents = out["entities"]["concept_8c70b25cbbbe8e7935bbc705"]
    matches = [
        result("search_react_concept", "matches", concept["ref"], "ReAct", "Exact sourced method name", "displayName", "exact", 1,
               [pointer(PRIMARY_KEY, "/methodName")], action("open_object", concept["ref"])),
        result("search_react_paper", "matches", paper["ref"], paper["displayName"], "Title starts with ReAct; not an exact full-title query", "displayName", "prefix", 3,
               [pointer(PRIMARY_KEY, "/title")], action("open_source", paper["ref"], primary["url"]))]
    related = [
        result("search_react_person", "related", people["ref"], people["displayName"],
               "Stored watch rationale explicitly names ReAct; not proof of author identity", "directory.rationale", "curated", 5,
               [pointer("wb_directory_records:person_shunyu_yao", "/payload/why")], action("open_object", people["ref"])),
        result("search_react_agents", "related", agents["ref"], agents["displayName"],
               "Research-agent reading guide connects reasoning/action loops; catalogue topic association only", "research guide", "curated", 5,
               [pointer(guide_key, "/text")], action("open_object", agents["ref"]))]
    mentions = []
    for suffix, key, fields in (("index", index_key, index), ("guide", guide_key, guide)):
        obj = out["entities"]["fixture_document_react_" + suffix]["ref"]
        text_line = next(line for line in fields["text"].splitlines() if "ReAct" in line and not line.startswith("#"))
        mentions.append(result("search_react_mention_" + suffix, "mentioned_in", obj, fields["path"],
                               "Exact repository-text mention; not captured news", "repository.section", "mention", 7,
                               [pointer(key, "/text")], action("open_repository", obj, fields["path"]),
                               {"text": text_line, "sourceRefs": [pointer(key, "/text")]}))
    response = {"contractVersion": CONTRACT, "id": "search-react", "query": "ReAct", "intent": "library",
                "scope": "Selected fixture objects plus two repository reference sections", "asOf": date(PREPARED_ON),
                "groups": {k: {"items": items, "total": len(items), "cursor": None, "truncated": False, "issues": []}
                           for k, items in (("matches", matches), ("related", related), ("mentioned_in", mentions))},
                "issues": [{"code": "no_captured_react_mention", "detail": "No exact-case ReAct hit in 22 exported local Reader bodies; all runtime bodies were not searched"}]}
    out["searches"].append(response)
    graph_search = json.loads(json.dumps(response))
    graph_search.update(id="search-react-graph-find", intent="graph_find", scope="Selected method/work objects; body search disabled")
    graph_search["groups"]["related"]["items"] = []
    graph_search["groups"]["related"]["total"] = 0
    graph_search["groups"]["mentioned_in"]["items"] = []
    graph_search["groups"]["mentioned_in"]["total"] = 0
    graph_search["issues"] = []
    for item in graph_search["groups"]["matches"]["items"]:
        item["action"] = action("recenter", item["object"])
    out["searches"].append(graph_search)


def build_synthetic():
    out = empty_bundle("synthetic", None)
    key = "synthetic:history-question-monitoring"
    story = {"disclaimer": "Entirely fictional contract scenario. No real-world person, affiliation, result or receipt.",
             "people": {"fixture_person_a": "Example Researcher A", "fixture_person_b": "Example Researcher B"},
             "labs": {"fixture_lab_a": "Example Lab A", "fixture_team_b": "Example Team B"},
             "works": {"fixture_work_a": "Example Adaptive Search Study"},
             "concepts": {"fixture_concept_a": "Example Search Budget Method"},
             "hypothesis": "An adaptive evidence-acquisition budget might reduce repeated retrieval without reducing source coverage.",
             "answer": "The proposed policy might avoid repeated retrieval while retaining required source coverage on the same workload.",
             "question1": "What controls retrieval efficiency for the same search workload?",
             "question2": "Does adaptive allocation reduce end-to-end latency at unchanged source coverage on the same workload?",
             "reframed": "Does this mechanism transfer to a different workload and source distribution?",
             "thread": "Example acquisition-efficiency inquiry",
             "support": "One fictional trace reuses prior results and retains required source categories on the same workload.",
             "contradiction": "Another fictional trace omits one required source category on the same workload.",
             "oldFrom": "2023", "oldTo": "2025", "newFrom": "2025",
             "signalTitle": "Example study announced", "signalDay": "2026-09-01"}
    add_record(out, key, "synthetic_contract_case", "history-question-monitoring", story)
    def p(path):
        return [pointer(key, path)]
    for bucket, kind in (("people", "person"), ("labs", "lab"), ("works", "work"), ("concepts", "concept")):
        for id_, name in story[bucket].items():
            if id_ == "fixture_team_b":
                kind = "team"
            e = snapshot(ref(id_, kind), name, None, "synthetic_contract_case", {"/displayName": p(f"/{bucket}/{id_}")})
            e.update(identityState="resolved", tracking="not_tracked")
            e["gaps"] = [{"code": "fictional", "detail": story["disclaimer"]}]
            out["entities"][id_] = e
    a = out["entities"]["fixture_person_a"]["ref"]
    lab_a = out["entities"]["fixture_lab_a"]["ref"]
    team_b = out["entities"]["fixture_team_b"]["ref"]
    work = out["entities"]["fixture_work_a"]["ref"]
    concept = out["entities"]["fixture_concept_a"]["ref"]
    fictional = "State-machine example only; not a verified real-world fact"
    f1 = assertion("fixture_affiliation_a", a, "affiliated_with", lab_a, "factual", "supported", "fictional_case", fictional,
                   "synthetic_contract_case", {"/subject": p("/people"), "/object": p("/labs")})
    f1.update(validFrom=date(story["oldFrom"], "year"), validTo=date(story["oldTo"], "year"),
              intervalConvention="source_unspecified", freshness="historical")
    f1["provenance"].update({"/validFrom": p("/oldFrom"), "/validTo": p("/oldTo")})
    old_relation = put_assertion(out, f1, "Past affiliation; year boundaries uncertain")
    # A correction of one assertion keeps its ID/revision; a new appointment gets another ID.
    f2 = json.loads(json.dumps(f1))
    f2.update(revision=2, supersedes=revision(f1["id"]), revisionAction="correction",
              revisionReason="Clarify the fictional end boundary without rewriting the original assertion",
              qualifiers={"boundaryNote": "End within 2025; exact day unknown"})
    old_corrected_relation = put_assertion(out, f2, "Past affiliation; corrected boundary qualifier")
    f3 = assertion("fixture_affiliation_b", a, "affiliated_with", team_b, "factual", "supported", "fictional_case", fictional,
                   "synthetic_contract_case", {"/subject": p("/people"), "/object": p("/labs")})
    f3.update(validFrom=date(story["newFrom"], "year"), intervalConvention="source_unspecified",
              qualifiers={"currentBasis": "Fictional source explicitly says current; unknown end alone is not enough"})
    f3["provenance"]["/validFrom"] = p("/newFrom")
    current_relation = put_assertion(out, f3, "Current affiliation (fictional source statement)")
    parallel = assertion("fixture_parallel_role", a, "holds_role_at", lab_a, "factual", "supported", "fictional_case", fictional,
                         "synthetic_contract_case", {"/subject": p("/people"), "/object": p("/labs")})
    parallel.update(validFrom=date(story["newFrom"], "year"), intervalConvention="source_unspecified",
                    qualifiers={"role": "Fictional advisory appointment", "currentBasis": "Explicit parallel role in contract case"})
    parallel["provenance"]["/validFrom"] = p("/newFrom")
    parallel_relation = put_assertion(out, parallel, "Parallel advisory role (fictional)")
    for fact in (f1, f2, f3, parallel):
        eid = f'fixture_evidence_{fact["id"]}_r{fact["revision"]}'
        fact["evidenceIds"] = [eid]
        out["evidence"][eid] = {
            "id": eid, "source": {"kind": "synthetic", "caseId": "history-question-monitoring"},
            "quote": None, "scope": "Fictional appointment and date-precision example",
            "uses": [{"target": {**revision(fact["id"], fact["revision"]), "kind": "assertion"},
                      "polarity": "supports", "scope": "Contract history example only"}],
            "limitations": [story["disclaimer"]], **trace("synthetic_contract_case", {"/scope": p("/disclaimer")})}
        # Refresh read projections after the evidence reference is attached.
        existing = out["relations"][f'relation_{fact["id"]}_r{fact["revision"]}']
        put_assertion(out, fact, existing["label"])
    candidate = assertion("fixture_candidate_affiliation", out["entities"]["fixture_person_b"]["ref"], "affiliated_with", lab_a,
                          "factual", "candidate", "fictional_case", "Homepage difference is insufficient to confirm membership",
                          "synthetic_contract_case", {"/subject": p("/people"), "/object": p("/labs")})
    candidate_relation = put_assertion(out, candidate, "Possible affiliation; not verified")
    withdrawn = json.loads(json.dumps(candidate))
    withdrawn.update(revision=2, supersedes=revision(candidate["id"]), revisionAction="retraction",
                     revisionReason="Withdraw the unsupported homepage-based inference; membership is not proven false")
    put_assertion(out, withdrawn)
    hypothesis = assertion("fixture_hypothesis_transfer", work, "possible_transfer", concept,
                           "research_hypothesis", "unresolved", "fictional_case", story["hypothesis"],
                           "synthetic_contract_case", {"/qualifiers": p("/hypothesis")})
    hypothesis["qualifiers"] = {"prediction": story["hypothesis"], "falsification": "No benefit at matched coverage, or benefit disappears on workload shift"}
    hypothesis_relation = put_assertion(out, hypothesis, "Possible mechanism transfer")
    out["entities"][a["id"]].update(currentFactRefs=[revision(f3["id"]), revision(parallel["id"])], historyAvailable=True)
    thread_id, question_id, reframe_id = "fixture_thread_a", "fixture_question_a", "fixture_question_reframed"
    thread2_id = "fixture_thread_b"
    q1 = {"questionId": question_id, "revision": 1, "text": story["question1"],
          "scope": {"objectRefs": [work, concept], "target": "Same workload retrieval efficiency", "answerCriteria": "Operational metric not yet fixed"},
          "recordedAt": None, "supersedesRevision": None, "changeReason": "Initial fictional inquiry",
          **trace("synthetic_contract_case", {"/text": p("/question1")})}
    q2 = json.loads(json.dumps(q1))
    q2.update(revision=2, text=story["question2"], supersedesRevision=1,
              changeReason="Clarifies metric and unchanged coverage while retaining the same target",
              scope={"objectRefs": [work, concept], "target": "Same workload retrieval efficiency",
                     "answerCriteria": "Lower end-to-end latency with matched source coverage"},
              provenance={"/text": p("/question2")})
    q3 = json.loads(json.dumps(q1))
    q3.update(questionId=reframe_id, text=story["reframed"],
              scope={"objectRefs": [work, concept], "target": "Cross-workload transfer", "answerCriteria": "Maintain matched coverage on a different distribution"},
              changeReason="New population/application changes the inquiry target",
              provenance={"/text": p("/reframed")})
    for q in (q1, q2, q3):
        out["questionRevisions"][f'{q["questionId"]}@{q["revision"]}'] = q
    answer_id = "fixture_answer_a"
    evidence_ids = ["fixture_evidence_support", "fixture_evidence_contradict"]
    for eid, field, polarity in zip(evidence_ids, ("support", "contradiction"), ("supports", "contradicts")):
        out["evidence"][eid] = {"id": eid, "source": {"kind": "synthetic", "caseId": "history-question-monitoring"},
                                "quote": story[field], "scope": "Fictional candidate answer; not measured results",
                                "uses": [{"target": {**revision(answer_id), "kind": "answer"}, "polarity": polarity,
                                          "scope": "Same workload; fictional trace only"}],
                                "limitations": [story["disclaimer"]], **trace("synthetic_contract_case", {"/quote": p("/" + field)})}
    out["answers"][answer_id + "@1"] = {"id": answer_id, "revision": 1, "question": revision(question_id, 2),
                                        "text": story["answer"], "assertionRefs": [revision(hypothesis["id"])],
                                        "evidenceIds": evidence_ids, "state": "disputed", "limitations": ["Not measured; coverage contradiction unresolved"],
                                        **trace("synthetic_contract_case", {"/text": p("/answer")})}
    for id_, rev, field in ((question_id, 2, "question2"), (reframe_id, 1, "reframed")):
        out["questions"][id_] = {"id": id_, "currentRevision": rev,
                                "revisionIds": [f"{id_}@{r}" for r in range(1, rev + 1)],
                                "status": "investigating" if rev == 2 else "open", "linkedObjects": [a, lab_a, work, concept],
                                "threadIds": [thread_id, thread2_id] if rev == 2 else [thread_id],
                                "relevantEvidence": [{"evidenceId": evidence_ids[0], "purpose": "motivated_question"}],
                                "candidateAnswerRefs": [revision(answer_id)] if rev == 2 else [],
                                "reframes": [{"questionId": question_id, "reason": "New workload and intended application"}] if rev == 1 else [],
                                "childQuestionIds": [], "nextInvestigationStep": "Compare matched workloads, define coverage and inspect omissions",
                                "gaps": [{"code": "unresolved", "detail": "No evaluated answer or real experiment"}],
                                **trace("synthetic_contract_case", {"/currentRevision": p("/" + field)})}
    for id_, title in ((thread_id, story["thread"]), (thread2_id, "Example coverage-review inquiry")):
        out["threads"][id_] = {"id": id_, "title": title, "dossierId": None, "scope": "Fictional cross-object method inquiry",
                               "status": "investigating", "objectLinks": [
                                   {"object": obj, "role": "subject_of_inquiry", "reason": "Fictional comparison case"} for obj in (a, lab_a, work, concept)],
                               "questionIds": [question_id, reframe_id] if id_ == thread_id else [question_id],
                               "signalIds": [], "progress": [], "nextInvestigationStep": "Assess conflicting candidate-answer evidence",
                               "gaps": [{"code": "not_persisted", "detail": story["disclaimer"]}],
                               **trace("synthetic_contract_case", {"/scope": p("/thread")})}
    out["trackedEntities"]["fixture_tracking_a"] = {"id": "fixture_tracking_a", "target": a, "state": "paused",
                                                   "reason": "Explicit fictional subscription, not implied by discovery",
                                                   "allowedChannelUrls": [], "threadIds": [thread_id], "questionIds": [question_id],
                                                   "budget": None, **trace("synthetic_contract_case", {"/target": p("/people")})}
    out["entities"][a["id"]]["tracking"] = "paused"
    out["signals"]["fixture_signal_unassigned"] = {
        "id": "fixture_signal_unassigned", "title": story["signalTitle"], "signalType": "work_announced",
        "state": "supported", "involvedObjects": [{"object": work, "role": "announced_work"}],
        "occurredAt": date(story["signalDay"]), "publishedAt": date(story["signalDay"]),
        "observedAt": None, "recordedAt": None, "timeBasis": "published", "sourceUrl": None,
        "documentId": None, "documentVersionId": None, "threadIds": [], "questionIds": [], "evidenceIds": [],
        "interpretationState": "unavailable", "gaps": [{"code": "fictional", "detail": story["disclaimer"]}],
        **trace("synthetic_contract_case", {"/title": p("/signalTitle"), "/publishedAt": p("/signalDay")})}
    out["monitoringCases"] = [{"id": "fixture_monitoring_homepage", "target": out["entities"]["fixture_person_b"]["ref"],
                              "capture": {"id": "fixture_capture", "state": "success", "detail": "Fictional transport/content success, not affiliation verification"},
                              "observations": [{"id": "fixture_observation_before", "versionLabel": "fictional-v1", "observedAt": None},
                                               {"id": "fixture_observation_after", "versionLabel": "fictional-v2", "observedAt": None}],
                              "candidateChange": {"id": "fixture_change", "meaning": "affiliation_changed", "state": "unresolved",
                                                  "beforeObservationId": "fixture_observation_before", "afterObservationId": "fixture_observation_after",
                                                  "reason": "Homepage text differs; target membership is not confirmed"},
                              "verifiedSignalId": None, "revisedFactRef": None,
                              **trace("synthetic_contract_case", {"/target": p("/people")})}]
    out["neighborhoods"] = [
        neighborhood(out, "fictional-history-requested", a["id"], [a["id"], lab_a["id"], team_b["id"]],
                     [old_corrected_relation, current_relation, parallel_relation], 1, False, history=True),
        neighborhood(out, "fictional-hypothesis-requested", work["id"], [work["id"], concept["id"]],
                     [hypothesis_relation], 1, False, hypotheses=True)]
    out["neighborhoods"][0]["nodes"][1].update(memberships=["history", "context"],
                                             inclusionReason="Past membership and separately sourced parallel current role; query memberships overlap")
    out["neighborhoods"][0]["nodes"][2].update(primaryGroup="context", memberships=["context"],
                                             inclusionReason="Current appointment retained alongside requested history")
    out["scenarios"] = [{"id": "history-question-monitoring", "refs": [a, lab_a, team_b, work, concept, ref(question_id, "question"), ref(thread_id, "thread")],
                         "purpose": "History/revision, unresolved question, many-to-many threads, unassigned signal and candidate factual claim",
                         "limitation": story["disclaimer"]}]
    return out


def write_json(path, payload):
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def main():
    base = json.loads((HERE.parent / "fixtures.json").read_text())
    write_json(HERE / "grounded.json", build_grounded(base))
    write_json(HERE / "synthetic.json", build_synthetic())
    print("Wrote two offline contract bundles; no runtime database opened")


if __name__ == "__main__":
    main()
