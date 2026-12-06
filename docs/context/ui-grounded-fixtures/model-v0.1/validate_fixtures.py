"""Contract/provenance validation, not runtime or Figma acceptance."""
from __future__ import annotations

import argparse
import json
import re
from collections import deque
from pathlib import Path

from build_fixtures import CONTRACT, HERE, ROOT, build_grounded, build_synthetic, digest


def require(condition, message):
    if not condition:
        raise ValueError(message)


def resolve(value, path):
    require(path.startswith("/") or path == "", "Invalid JSON pointer")
    if not path:
        return value
    for part in path[1:].split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        value = value[int(part)] if isinstance(value, list) else value[part]
    return value


def revision_key(value):
    return f'{value["id"]}@{value["revision"]}'


def check_bundle(bundle):
    require(bundle["contractVersion"] == CONTRACT, "Unsupported contract version")
    require(bundle["datasetClass"] in ("grounded", "synthetic"), "Dataset class missing")
    records = bundle["provenanceRecords"]
    for key, record in records.items():
        require(record["sha256"] == digest(record["fields"]), "Record hash mismatch: " + key)
    pointer_count = 0
    def walk(value):
        nonlocal pointer_count
        if isinstance(value, dict):
            if "record" in value and "path" in value:
                require(value["record"] in records, "Missing provenance record")
                try:
                    resolve(records[value["record"]]["fields"], value["path"])
                except (KeyError, IndexError, ValueError, TypeError) as exc:
                    raise ValueError("Missing source pointer: " + str(value)) from exc
                pointer_count += 1
            if "value" in value and "precision" in value:
                patterns = {"year": r"\d{4}", "month": r"\d{4}-\d{2}", "day": r"\d{4}-\d{2}-\d{2}",
                            "timestamp": r"\d{4}-\d{2}-\d{2}T.+(?:Z|[+-]\d{2}:\d{2})"}
                require(value["precision"] in patterns and re.fullmatch(patterns[value["precision"]], value["value"]),
                        "Date precision/value mismatch")
            if "origin" in value:
                require(bool(value.get("provenance")), "Traceable view missing provenance")
                if bundle["datasetClass"] == "synthetic":
                    require(value["origin"] == "synthetic_contract_case", "Mixed fictional/real origins")
                else:
                    require(value["origin"] != "synthetic_contract_case", "Fictional view in grounded bundle")
            for key, child in value.items():
                # Legacy source payloads have their own `origin`; they are data, not DTOs.
                if key != "provenanceRecords":
                    walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)
    walk(bundle)

    def object_exists(obj):
        id_, kind = obj["id"], obj["kind"]
        tables = {"signal": "signals", "question": "questions", "thread": "threads"}
        if kind in tables:
            require(id_ in bundle[tables[kind]], "Missing typed object: " + id_)
        else:
            require(id_ in bundle["entities"] and bundle["entities"][id_]["ref"]["kind"] == kind,
                    "Object kind/id mismatch: " + id_)

    for id_, e in bundle["entities"].items():
        require(e["ref"]["id"] == id_, "Snapshot key mismatch")
        require(e.get("asOf") is not None and e.get("freshness") in ("unknown", "historical", "recent_observation"),
                "Snapshot cutoff/freshness missing")
        if bundle["datasetClass"] == "synthetic":
            require(id_.startswith("fixture_"), "Synthetic case reused a production ID")
        for obj in e["researchDirectionRefs"] + e["recommendedWorkRefs"]:
            object_exists(obj)
        for revision in e["currentFactRefs"]:
            key = revision_key(revision)
            require(key in bundle["temporalFacts"], "Current snapshot references nonexistent fact")
            fact = bundle["temporalFacts"][key]
            require(fact["subject"] == e["ref"] and fact["verification"]["state"] == "supported"
                    and fact["freshness"] != "historical" and fact["revisionAction"] != "retraction"
                    and not any(a["supersedes"] == revision for a in bundle["assertions"].values()),
                    "Historical/unsupported/withdrawn fact promoted to current")

    for key, assertion in bundle["assertions"].items():
        require(key == revision_key(assertion), "Assertion revision key mismatch")
        require(assertion.get("asOf") is not None and assertion.get("freshness") in ("unknown", "historical", "recent_observation"),
                "Assertion cutoff/freshness missing")
        action = assertion.get("revisionAction")
        require(action in ("assertion", "correction", "retraction", "supersession"), "Unknown assertion revision action")
        if action != "assertion":
            require(assertion["supersedes"] is not None, "Revision action requires prior revision")
            require(bool((assertion.get("revisionReason") or "").strip()), "Revision action requires reason")
        else:
            require(assertion["supersedes"] is None, "Superseding assertion needs explicit revision action")
        object_exists(assertion["subject"])
        if assertion["object"]["kind"] == "reference":
            object_exists(assertion["object"]["ref"])
        require(assertion["epistemicCategory"] in ("factual", "semantic", "research_hypothesis"), "Missing category")
        require(assertion["verification"]["state"] in ("candidate", "supported", "disputed", "unresolved", "refuted"),
                "Unknown verification state")
        if assertion["verification"]["basis"] == "catalogue_assignment":
            require(assertion["predicate"] in ("topic_overlap", "recommended_reading")
                    and assertion["epistemicCategory"] == "semantic", "Catalogue assignment cannot establish authorship or stronger factual relations")
        if assertion["epistemicCategory"] == "factual" and assertion["verification"]["state"] == "supported":
            require(bool(assertion["evidenceIds"]), "Supported factual assertion lacks scoped evidence")
        if assertion["supersedes"]:
            prior = assertion["supersedes"]
            require(revision_key(prior) in bundle["assertions"] and prior["id"] == assertion["id"]
                    and prior["revision"] < assertion["revision"], "Invalid supersession")
        for eid in assertion["evidenceIds"]:
            require(eid in bundle["evidence"], "Assertion evidence missing")
    for key, fact in bundle["temporalFacts"].items():
        require(fact["epistemicCategory"] == "factual" and fact == bundle["assertions"].get(key),
                "Temporal read projection diverged from assertion")
    for relation in bundle["relations"].values():
        assertion = bundle["assertions"].get(revision_key(relation["assertion"]))
        require(assertion is not None, "Relation assertion missing")
        require(relation["from"] == assertion["subject"] and relation["to"] == assertion["object"].get("ref")
                and relation["meaning"] == assertion["predicate"]
                and relation["epistemicCategory"] == assertion["epistemicCategory"]
                and relation["verification"] == assertion["verification"], "Relation dimensions diverged from assertion")
        require(relation["evidenceIds"] == assertion["evidenceIds"], "Relation evidence diverged from assertion")

    for evidence in bundle["evidence"].values():
        require(bool(evidence["scope"]), "Evidence scope missing")
        for use in evidence["uses"]:
            kind = use["target"]["kind"]
            require(kind in ("assertion", "answer", "hypothesis"), "Evidence cannot support a question")
            table = "answers" if kind == "answer" else "assertions"
            target = bundle[table].get(revision_key(use["target"]))
            require(target is not None, "Evidence target revision missing")
            if kind == "hypothesis":
                require(target["epistemicCategory"] == "research_hypothesis", "Hypothesis target category mismatch")
            require(use["polarity"] in ("supports", "contradicts", "qualifies") and bool(use["scope"]), "Evidence use unspecified")
        source = evidence["source"]
        if source["kind"] == "repository":
            text = (ROOT / source["path"]).read_bytes()
            import hashlib
            require(hashlib.sha256(text).hexdigest() == source["sha256"], "Repository evidence locator drifted")
        require(not (bundle["datasetClass"] == "grounded" and source["kind"] == "synthetic"), "Synthetic evidence in real bundle")

    for signal in bundle["signals"].values():
        for obj in signal["involvedObjects"]:
            object_exists(obj["object"])
        for id_ in signal["threadIds"]:
            require(id_ in bundle["threads"], "Signal thread missing")
        for id_ in signal["questionIds"]:
            require(id_ in bundle["questions"], "Signal question missing")
        if signal["timeBasis"] == "published":
            require(signal["publishedAt"] is not None, "Published time basis without publication time")
    for key, q in bundle["questionRevisions"].items():
        require(key == f'{q["questionId"]}@{q["revision"]}' and q["questionId"] in bundle["questions"], "Question revision key missing")
        for obj in q["scope"]["objectRefs"]:
            object_exists(obj)
        if q["supersedesRevision"] is not None:
            require(q["supersedesRevision"] < q["revision"] and f'{q["questionId"]}@{q["supersedesRevision"]}' in bundle["questionRevisions"],
                    "Question revision chain missing")
    for key, answer in bundle["answers"].items():
        require(key == revision_key(answer), "Answer revision key mismatch")
        require(revision_key(answer["question"]) in bundle["questionRevisions"], "Answer question revision missing")
        for ar in answer["assertionRefs"]:
            require(revision_key(ar) in bundle["assertions"], "Answer assertion missing")
        require(all(e in bundle["evidence"] for e in answer["evidenceIds"]), "Answer evidence missing")
    for question in bundle["questions"].values():
        require(f'{question["id"]}@{question["currentRevision"]}' in bundle["questionRevisions"], "Current question revision missing")
        require(all(key in bundle["questionRevisions"] for key in question["revisionIds"]), "Question history missing")
        for obj in question["linkedObjects"]:
            object_exists(obj)
        for answer in question["candidateAnswerRefs"]:
            require(revision_key(answer) in bundle["answers"], "Candidate answer missing")
        if question["status"] == "resolved":
            require(any(bundle["answers"][revision_key(a)]["state"] == "supported"
                        and bundle["answers"][revision_key(a)]["question"] ==
                        {"id": question["id"], "revision": question["currentRevision"]}
                        for a in question["candidateAnswerRefs"]), "Question resolved without supported answer for current revision")
        for link in question["relevantEvidence"]:
            require(link["evidenceId"] in bundle["evidence"] and link["purpose"] in ("relevant_background", "motivated_question"),
                    "Question evidence must be relevance, not support")
        for link in question["reframes"]:
            require(link["questionId"] in bundle["questions"] and link["questionId"] != question["id"], "Invalid question reframe")
        for id_ in question["threadIds"]:
            require(id_ in bundle["threads"] and question["id"] in bundle["threads"][id_]["questionIds"], "Question/thread inverse mismatch")
    for thread in bundle["threads"].values():
        for link in thread["objectLinks"]:
            object_exists(link["object"])
        for id_ in thread["questionIds"]:
            require(id_ in bundle["questions"] and thread["id"] in bundle["questions"][id_]["threadIds"], "Thread/question inverse mismatch")
    for tracked in bundle["trackedEntities"].values():
        object_exists(tracked["target"])
        require(tracked["state"] == bundle["entities"][tracked["target"]["id"]]["tracking"], "Tracking snapshot mismatch")
    for search in bundle["searches"]:
        seen = set()
        for group, value in search["groups"].items():
            require(value["total"] >= len(value["items"]), "Search count smaller than page")
            require([i["rankTier"] for i in value["items"]] == sorted(i["rankTier"] for i in value["items"]), "Search ranking reversed")
            for item in value["items"]:
                object_exists(item["object"])
                require(item["object"]["id"] not in seen, "Duplicate object across search groups")
                seen.add(item["object"]["id"])
                require(item["group"] == group and all(isinstance(item.get(f), str) and item[f].strip()
                                                       for f in ("matchReason", "matchedField")),
                        "Search explanation/group missing")
                require(item["action"]["target"] == item["object"], "Search navigation target mismatch")
                if search["intent"] == "graph_find":
                    require(group != "mentioned_in" and item["object"]["kind"] not in ("document", "signal")
                            and item["action"]["type"] == "recenter", "Graph Find leaked body results")
    for graph in bundle["neighborhoods"]:
        query = graph["query"]
        node_ids = {n["object"]["id"] for n in graph["nodes"]}
        require(len(node_ids) == len(graph["nodes"]) and graph["center"]["id"] in node_ids, "Graph center/unique nodes missing")
        require(len(node_ids) <= query["nodeLimit"] and query["includeMentions"] is False, "Graph query constraints violated")
        adjacent = {id_: set() for id_ in node_ids}
        for rid in graph["relationIds"]:
            edge = bundle["relations"][rid]
            a, b = edge["from"]["id"], edge["to"]["id"]
            require(a in node_ids and b in node_ids, "Graph endpoint missing")
            adjacent[a].add(b)
            adjacent[b].add(a)
            require(query["includeHypotheses"] or edge["epistemicCategory"] != "research_hypothesis", "Default graph includes hypothesis")
            claim = bundle["assertions"][revision_key(edge["assertion"])]
            require(query["includeHistory"] or claim["freshness"] != "historical", "Default graph includes stale affiliation")
        distances = {graph["center"]["id"]: 0}
        queue = deque(distances)
        while queue:
            current = queue.popleft()
            for other in adjacent[current] - distances.keys():
                distances[other] = distances[current] + 1
                queue.append(other)
        require(set(distances) == node_ids, "Graph disconnected")
        for node in graph["nodes"]:
            object_exists(node["object"])
            require(node["hopCount"] == distances[node["object"]["id"]] <= query["maxHops"], "Graph hop bounds incorrect")
            require(node["primaryGroup"] in node["memberships"] and node["inclusionReason"], "Graph group reason missing")
            contexts = node.get("relationContext", [])
            incident = {rid for rid in graph["relationIds"]
                        if node["object"] in (bundle["relations"][rid]["from"], bundle["relations"][rid]["to"])}
            require(len(contexts) == len(incident) and {c["relationId"] for c in contexts} == incident,
                    "Neighborhood relation context incomplete")
            for context in contexts:
                edge = bundle["relations"][context["relationId"]]
                claim = bundle["assertions"][revision_key(edge["assertion"])]
                temporal = ("historical" if claim["freshness"] == "historical" else
                            "current" if claim["qualifiers"].get("currentBasis") else
                            "atemporal" if claim["intervalConvention"] == "not_applicable" else "unknown")
                require(context["assertion"] == edge["assertion"] and context["evidenceIds"] == edge["evidenceIds"]
                        and context["verification"] == edge["verification"] and context["temporalStatus"] == temporal,
                        "Neighborhood relation context diverged")
            if node["object"] != graph["center"] and not query["includeIdentityCandidates"]:
                require(bundle["entities"][node["object"]["id"]]["identityState"] == "resolved", "Default graph promoted candidate identity")
    for case in bundle["monitoringCases"]:
        object_exists(case["target"])
        require(not case["observations"] or case["capture"]["state"] == "success", "Observation requires successful CaptureResult")
        if case["candidateChange"]:
            ids = {o["id"] for o in case["observations"]}
            require(case["candidateChange"]["beforeObservationId"] in ids
                    and case["candidateChange"]["afterObservationId"] in ids, "Change observation lineage missing")
            if case["candidateChange"]["state"] != "supported":
                require(case["verifiedSignalId"] is None and case["revisedFactRef"] is None, "Unresolved change promoted to fact")
        if case["verifiedSignalId"] is not None:
            require(case["candidateChange"] is not None and case["candidateChange"]["state"] == "supported",
                    "Signal requires supported CandidateChange")
            signal = bundle["signals"].get(case["verifiedSignalId"])
            require(signal is not None and signal["state"] == "supported"
                    and any(i["object"] == case["target"] for i in signal["involvedObjects"]),
                    "Monitoring Signal is not verified for target")
        if case["revisedFactRef"] is not None:
            require(case["verifiedSignalId"] is not None, "Assertion revision requires verified Signal")
            fact = bundle["temporalFacts"].get(revision_key(case["revisedFactRef"]))
            require(fact is not None and fact["subject"] == case["target"] and fact["revisionAction"] != "assertion",
                    "Monitoring AssertionRevision missing or not target-bound")
    return {"datasetClass": bundle["datasetClass"], "sourcePointerChecks": pointer_count,
            "objects": len(bundle["entities"]), "assertionRevisions": len(bundle["assertions"]),
            "factualRevisions": len(bundle["temporalFacts"]), "signals": len(bundle["signals"]),
            "evidenceReferences": len(bundle["evidence"]), "questions": len(bundle["questions"]),
            "threads": len(bundle["threads"]), "searchCases": len(bundle["searches"]),
            "neighborhoodCases": len(bundle["neighborhoods"])}


def validate(grounded, synthetic, base):
    results = [check_bundle(grounded), check_bundle(synthetic)]
    require(grounded == build_grounded(base), "Grounded fixture drifted from audited snapshot/primary metadata/repository text")
    require(synthetic == build_synthetic(), "Fictional fixture drifted from explicit contract story")
    return {"contractVersion": CONTRACT, "status": "passed", "preparedOn": grounded["preparedOn"],
            "checks": results, "runtimeDatabaseOpened": False, "runtimeImplementationVerified": False,
            "figmaVisualsChanged": False, "externalPrimaryScope": "Manual metadata/abstract check; not experiment replication"}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--receipt", type=Path)
    parser.add_argument("--emit-typecheck", type=Path)
    parser.add_argument("--validated-on", type=str)
    args = parser.parse_args()
    grounded = json.loads((HERE / "grounded.json").read_text())
    synthetic = json.loads((HERE / "synthetic.json").read_text())
    base = json.loads((HERE.parent / "fixtures.json").read_text())
    receipt = validate(grounded, synthetic, base)
    if args.validated_on:
        require(re.fullmatch(r"\d{4}-\d{2}-\d{2}", args.validated_on), "Validation day must be YYYY-MM-DD")
        receipt["validatedOn"] = args.validated_on
    if args.receipt:
        args.receipt.parent.mkdir(parents=True, exist_ok=True)
        args.receipt.write_text(json.dumps(receipt, indent=2) + "\n")
    if args.emit_typecheck:
        args.emit_typecheck.parent.mkdir(parents=True, exist_ok=True)
        import os
        target = ROOT / "docs/contracts/ui-read-model-v0.1.ts"
        relative = os.path.relpath(target.with_suffix(""), args.emit_typecheck.resolve().parent)
        args.emit_typecheck.write_text(
            f'import type {{ FixtureBundle }} from "{relative}";\n'
            + "const grounded = " + json.dumps(grounded, ensure_ascii=False) + " satisfies FixtureBundle;\n"
            + "const synthetic = " + json.dumps(synthetic, ensure_ascii=False) + " satisfies FixtureBundle;\n")
    print(json.dumps(receipt, indent=2))


if __name__ == "__main__":
    main()
