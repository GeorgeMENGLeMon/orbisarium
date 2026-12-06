"""Packet-only reference/provenance validation; never resolves local paths/URLs."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(fields):
    return hashlib.sha256(json.dumps(fields, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def resolve(value, path):
    for part in path.lstrip("/").split("/") if path else []:
        part = part.replace("~1", "/").replace("~0", "~")
        value = value[int(part)] if isinstance(value, list) else value[part]
    return value


def revision_key(value):
    return f'{value["id"]}@{value["revision"]}'


def date_bounds(value):
    if value is None:
        return None
    text, precision = value["value"], value["precision"]
    patterns = {"year": r"\d{4}", "month": r"\d{4}-\d{2}", "day": r"\d{4}-\d{2}-\d{2}",
                "timestamp": r"\d{4}-\d{2}-\d{2}T.+(?:Z|[+-]\d{2}:\d{2})"}
    require(precision in patterns and re.fullmatch(patterns[precision], text), "Date precision mismatch")
    if precision == "timestamp":
        point = datetime.fromisoformat(text.replace("Z", "+00:00"))
        require(point.tzinfo is not None, "Timestamp timezone missing")
        return point, point
    point = datetime.strptime(text, {"year": "%Y", "month": "%Y-%m", "day": "%Y-%m-%d"}[precision]).replace(tzinfo=timezone.utc)
    if precision == "year":
        end = point.replace(year=point.year + 1)
    elif precision == "month":
        end = point.replace(year=point.year + 1, month=1) if point.month == 12 else point.replace(month=point.month + 1)
    else:
        end = point + timedelta(days=1)
    return point, end


def applicability(claim, cutoff):
    """Independent check of the frozen slice's 30-day fixture query policy."""
    if claim["revisionAction"] == "retraction":
        return "historical"
    start, end = date_bounds(claim["validFrom"]), date_bounds(claim["validTo"])
    if end:
        imprecise = claim["validTo"]["precision"] in ("year", "month")
        boundary = end[0] if claim["intervalConvention"] == "half_open" and not imprecise else end[1]
        if cutoff >= boundary:
            return "historical"
        if imprecise and cutoff >= end[0]:
            return "unknown"
    if start and cutoff < (start[0] if claim["validFrom"]["precision"] in ("day", "timestamp") else start[1]):
        return "unknown"
    if claim["intervalConvention"] == "not_applicable":
        return "atemporal"
    observed = date_bounds(claim["observedAt"])
    if claim["qualifiers"].get("currentBasis") and observed and observed[1] <= cutoff and cutoff - observed[0] <= timedelta(days=30):
        return "current"
    return "unknown"


def validate_export(packet):
    require(packet["exportVersion"] == "ui-fixture-export.v0.1", "Unexpected export version")
    require(packet["contractVersion"] == "ui-read.v0.1", "Unexpected frozen contract version")
    require(set(packet["datasets"]) == {"grounded", "synthetic"}, "Explicit fixture separation missing")
    counts = {"provenancePointers": 0, "objectRefs": 0, "revisionRefs": 0}
    coverage = {}
    for namespace, dataset in packet["datasets"].items():
        models, records = dataset["models"], dataset["models"]["provenanceRecords"]
        require(dataset["label"] == namespace.upper() and models["datasetClass"] == namespace,
                "Fixture dataset label mismatch")
        require(models["contractVersion"] == packet["contractVersion"], "Frozen model version mismatch")
        for key, record in records.items():
            require(record["sha256"] == digest(record["fields"]), "Source record hash mismatch: " + key)

        def source_pointer(p):
            require(p["record"] in records, "Missing provenance record: " + p["record"])
            try:
                value = resolve(records[p["record"]]["fields"], p["path"])
            except (KeyError, IndexError, TypeError, ValueError) as exc:
                raise ValueError("Missing provenance pointer: " + str(p)) from exc
            counts["provenancePointers"] += 1
            return value

        def object_ref(obj):
            kind, id_ = obj["kind"], obj["id"]
            table = {"signal": "signals", "question": "questions", "thread": "threads"}.get(kind)
            if table:
                require(id_ in models[table], "Missing typed object: " + id_)
            else:
                require(id_ in models["entities"] and models["entities"][id_]["ref"]["kind"] == kind,
                        "Missing or wrong-kind snapshot object: " + id_)
            counts["objectRefs"] += 1

        def revision_ref(value, table=None):
            key = revision_key(value)
            tables = [table] if table else ["assertions", "answers", "questionRevisions"]
            require(any(key in models[t] for t in tables), "Missing revision: " + key)
            counts["revisionRefs"] += 1

        def walk(value):
            if isinstance(value, list):
                for child in value:
                    walk(child)
            elif isinstance(value, dict):
                if "record" in value and "path" in value:
                    source_pointer(value)
                if "value" in value and "precision" in value:
                    date_bounds(value)
                if "id" in value and "kind" in value:
                    if "revision" in value:
                        table = "answers" if value["kind"] == "answer" else "assertions"
                        revision_ref(value, table)
                        if value["kind"] == "hypothesis":
                            require(models[table][revision_key(value)]["epistemicCategory"] == "research_hypothesis",
                                    "Wrong hypothesis category")
                    else:
                        object_ref(value)
                if set(value) == {"id", "revision"}:
                    revision_ref(value)
                if "origin" in value:
                    require(bool(value.get("provenance")), "Missing view provenance")
                    require((value["origin"] == "synthetic_contract_case") == (namespace == "synthetic"),
                            "Mixed grounded/synthetic view origin")
                arrays = {"evidenceIds": "evidence", "relationIds": "relations", "threadIds": "threads",
                          "questionIds": "questions", "childQuestionIds": "questions", "signalIds": "signals",
                          "revisionIds": "questionRevisions"}
                for field, table in arrays.items():
                    for id_ in value.get(field, []):
                        require(id_ in models[table], "Missing " + table + " ref: " + id_)
                if "evidenceId" in value:
                    require(value["evidenceId"] in models["evidence"], "Missing evidence ref")
                if "relationId" in value:
                    require(value["relationId"] in models["relations"], "Missing relation ref")
                for key, child in value.items():
                    if key != "provenanceRecords":
                        walk(child)
        walk(dataset)

        for id_, entity in models["entities"].items():
            require(id_ == entity["ref"]["id"], "Snapshot index mismatch")
            require(entity["asOf"] and entity["freshness"], "Snapshot as-of/freshness missing")
            if namespace == "synthetic":
                require(id_.startswith("fixture_"), "Synthetic production identity")
            for r in entity["currentFactRefs"]:
                fact = models["temporalFacts"].get(revision_key(r))
                require(fact and fact["subject"] == entity["ref"] and fact["verification"]["state"] == "supported"
                        and fact["revisionAction"] != "retraction" and fact["freshness"] != "historical"
                        and not any(a["supersedes"] == r for a in models["assertions"].values()),
                        "Historical/unsupported current fact")
                require(applicability(fact, date_bounds(entity["asOf"])[0]) in ("current", "atemporal"),
                        "Current fact has expired/unknown temporal applicability")
        for key, fact in models["temporalFacts"].items():
            require(fact == models["assertions"].get(key) and fact["epistemicCategory"] == "factual",
                    "Temporal projection differs from assertion")
        for key, claim in models["assertions"].items():
            require(key == revision_key(claim), "Assertion revision index mismatch")
            require(claim["epistemicCategory"] in ("factual", "semantic", "research_hypothesis"), "Unknown category")
            if claim["supersedes"]:
                revision_ref(claim["supersedes"], "assertions")
                prior = models["assertions"][revision_key(claim["supersedes"])]
                require(prior["id"] == claim["id"] and prior["revision"] < claim["revision"]
                        and prior["subject"] == claim["subject"] and prior["epistemicCategory"] == claim["epistemicCategory"]
                        and claim["revisionAction"] in ("correction", "supersession", "retraction") and claim["revisionReason"],
                        "Invalid assertion revision chain")
            else:
                require(claim["revisionAction"] == "assertion", "Revision action missing predecessor")
            if claim["verification"]["basis"] == "catalogue_assignment":
                require(claim["epistemicCategory"] == "semantic" and claim["predicate"] in ("topic_overlap", "recommended_reading"),
                        "Catalogue assignment cannot establish factual/authorship relations")
            if claim["verification"]["state"] == "supported" and claim["epistemicCategory"] == "factual":
                require(claim["evidenceIds"], "Supported fact lacks evidence")
                target = {"id": claim["id"], "revision": claim["revision"], "kind": "assertion"}
                require(any(u["target"] == target and u["polarity"] == "supports" and u["scope"]
                            for eid in claim["evidenceIds"] for u in models["evidence"][eid]["uses"]),
                        "Supported fact lacks exact scoped supporting use")
        for relation in models["relations"].values():
            revision_ref(relation["assertion"], "assertions")
            claim = models["assertions"][revision_key(relation["assertion"])]
            require(relation["from"] == claim["subject"] and relation["to"] == claim["object"].get("ref")
                    and relation["meaning"] == claim["predicate"] and relation["verification"] == claim["verification"]
                    and relation["evidenceIds"] == claim["evidenceIds"]
                    and relation["epistemicCategory"] == claim["epistemicCategory"], "Relation/assertion mismatch")
        for key, revision in models["questionRevisions"].items():
            require(key == f'{revision["questionId"]}@{revision["revision"]}' and revision["questionId"] in models["questions"],
                    "Question revision identity missing/mismatch")
            if revision["supersedesRevision"] is not None:
                require(f'{revision["questionId"]}@{revision["supersedesRevision"]}' in models["questionRevisions"],
                        "Question revision predecessor missing")
        for question in models["questions"].values():
            require(f'{question["id"]}@{question["currentRevision"]}' in models["questionRevisions"],
                    "Current question revision missing")
            for reframe in question["reframes"]:
                require(reframe["questionId"] in models["questions"], "Question reframe ref missing")
            for thread_id in question["threadIds"]:
                require(question["id"] in models["threads"][thread_id]["questionIds"], "Question/thread membership mismatch")
        for answer in models["answers"].values():
            revision_ref(answer["question"], "questionRevisions")
            for claim in answer["assertionRefs"]:
                revision_ref(claim, "assertions")
        for evidence in models["evidence"].values():
            source = evidence["source"]
            if source["kind"] == "document_version":
                require(source["versionId"] in dataset["documentVersions"], "Missing evidence document version")
                v = dataset["documentVersions"][source["versionId"]]
                require(v["documentId"] == source["documentId"] and v["contentHash"] == source["contentHash"],
                        "Evidence version/hash mismatch")
                require(source["anchorId"] is None, "Non-exported evidence anchor")
            elif source["kind"] == "synthetic":
                require(namespace == "synthetic" and any(r["recordId"] == source["caseId"] for r in records.values()),
                        "Missing synthetic provenance case")
            elif source["kind"] == "repository":
                require(any(r["fields"].get("path") == source["path"] and r["fields"].get("fileSha256") == source["sha256"]
                            and "text" in r["fields"] for r in records.values()), "Missing inline repository evidence")
            for use in evidence["uses"]:
                table = "answers" if use["target"]["kind"] == "answer" else "assertions"
                target = models[table][revision_key(use["target"])]
                require(evidence["id"] in target["evidenceIds"], "Evidence use lacks inverse revision attachment")

        for signal in models["signals"].values():
            time_field = {"occurred": "occurredAt", "published": "publishedAt", "observed": "observedAt"}.get(signal["timeBasis"])
            require(time_field is None or signal[time_field] is not None, "Signal time basis lacks corresponding date")
            if namespace == "grounded":
                for field in ("id", "title", "sourceUrl", "documentId", "documentVersionId", "publishedAt", "observedAt", "involvedObjects"):
                    pointers = signal["provenance"].get("/" + field, [])
                    require(pointers, "Signal provenance derivation missing: " + field)
                    p = pointers[0]
                    source = source_pointer(p)
                    transform = p.get("transform")
                    if transform == "timestamp_date":
                        source = {"value": source, "precision": "timestamp"} if source is not None else None
                    elif transform == "typed_event_roles":
                        source = [{"object": {"id": obj["id"], "kind": obj["kind"]}, "role": obj["role"]} for obj in source]
                    else:
                        require(transform is None, "Unsupported Signal provenance derivation")
                    require(signal[field] == source, "Signal provenance derivation mismatch: " + field)
            if signal["documentId"] is not None:
                require(signal["documentId"] in dataset["documents"], "Missing signal document")
            if signal["documentVersionId"] is not None:
                require(signal["documentVersionId"] in dataset["documentVersions"], "Missing signal document version")
                version = dataset["documentVersions"][signal["documentVersionId"]]
                require(version["documentId"] == signal["documentId"], "Signal/document version mismatch")
                require(dataset["documents"][signal["documentId"]]["canonicalUrl"] == signal["sourceUrl"],
                        "Signal/source URL mismatch")
        for version in dataset["documentVersions"].values():
            require(version["documentId"] in dataset["documents"], "Version document missing")
            require(version["representationId"] in dataset["representations"], "Version representation missing")
            representation = source_pointer(dataset["representations"][version["representationId"]])
            require(representation["document_id"] == version["documentId"] and representation["original_version_id"] == version["id"]
                    and representation["representation_sha256"] == version["bodyHash"], "Representation version/hash mismatch")
            require(version["bodyLocator"]["representationId"] == version["representationId"]
                    and version["bodyLocator"]["sha256"] == version["bodyHash"], "Body metadata locator mismatch")
            require(version["body"] is None and version["omissionReason"] == "rights_private_review_required",
                    "Unexpected full source body distribution")
            require(version["excerptRange"]["end"] - version["excerptRange"]["start"] == len(version["excerpt"]),
                    "Excerpt range mismatch")
            require(any(p["path"] == "/excerpt" and source_pointer(p) == version["excerpt"] for p in version["provenance"]),
                    "Document excerpt provenance derivation mismatch")
        for id_, p in dataset["repositoryDocuments"].items():
            require(id_ in models["entities"] and models["entities"][id_]["ref"]["kind"] == "document",
                    "Missing repository document snapshot")
            require(isinstance(source_pointer(p), str), "Inline repository text missing")
        for search in models["searches"]:
            for group, value in search["groups"].items():
                for item in value["items"]:
                    require(item["group"] == group and item["matchReason"] and item["matchedField"], "Search explanation missing")
                    require(item["action"]["target"] == item["object"], "Search navigation target mismatch")
                    if item["snippet"]:
                        require(item["snippet"]["sourceRefs"] and any(isinstance(source_pointer(p), str)
                                and item["snippet"]["text"] in source_pointer(p) for p in item["snippet"]["sourceRefs"]),
                                "Search snippet does not correspond to inline source")
                    if item["action"]["type"] == "open_repository":
                        require(item["object"]["id"] in dataset["repositoryDocuments"], "Missing inline search document")
        for graph in models["neighborhoods"]:
            ids = {n["object"]["id"] for n in graph["nodes"]}
            require(graph["center"]["id"] in ids, "Neighborhood center missing")
            for id_ in graph["relationIds"]:
                relation = models["relations"][id_]
                require(relation["from"]["id"] in ids and relation["to"]["id"] in ids, "Neighborhood edge endpoint missing")
            for node in graph["nodes"]:
                require(node["inclusionReason"] and node["memberships"], "Neighborhood inclusion explanation missing")
                for context in node["relationContext"]:
                    relation = models["relations"][context["relationId"]]
                    require(context["relationId"] in graph["relationIds"] and node["object"] in (relation["from"], relation["to"]),
                            "Neighborhood relation context is not incident on node")
                    require(context.get("epistemicCategory") == relation["epistemicCategory"], "Neighborhood category missing/mismatch")
                    require(context["assertion"] == relation["assertion"] and context["verification"] == relation["verification"]
                            and context["evidenceIds"] == relation["evidenceIds"], "Neighborhood relation context mismatch")
                    require(context["temporalStatus"] in ("current", "historical", "atemporal", "unknown"), "Temporal state missing")
                    claim = models["assertions"][revision_key(context["assertion"])]
                    prior = any(a["supersedes"] == context["assertion"] for a in models["assertions"].values())
                    expected = "historical" if prior else applicability(claim, datetime.fromisoformat(packet["projectionAsOf"]))
                    require(context["temporalStatus"] == expected, "Graph temporal applicability mismatch")
        view_tables = {"entitySnapshots": models["entities"], "searchResponses": {v["id"]: v for v in models["searches"]},
                       "localNeighborhoods": {v["id"]: v for v in models["neighborhoods"]}, "researchQuestions": models["questions"],
                       "researchThreads": models["threads"], "signals": models["signals"]}
        for kind, ids in dataset["views"].items():
            require(len(ids) == len(set(ids)) and all(id_ in view_tables[kind] for id_ in ids), "Missing/duplicate view index")
        coverage[namespace] = {"entities": len(models["entities"]), "relations": len(models["relations"]),
                               "signals": len(models["signals"]), "evidence": len(models["evidence"]),
                               "questions": len(models["questions"]), "threads": len(models["threads"]),
                               "documentVersions": len(dataset["documentVersions"]), "neighborhoods": len(models["neighborhoods"])}
    for case in packet["cases"]:
        require(case["dataset"] in packet["datasets"] and case["idRef"] in packet["datasets"][case["dataset"]]["views"][case["view"]],
                "Unresolved design case")
    return {"status": "passed", "unresolvedRefs": [], **counts, "coverage": coverage}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("packet", type=Path)
    parser.add_argument("--receipt", type=Path)
    parser.add_argument("--emit-typecheck", type=Path)
    args = parser.parse_args()
    packet = json.loads(args.packet.read_text())
    result = validate_export(packet)
    result["packetSha256"] = hashlib.sha256(args.packet.read_bytes()).hexdigest()
    if args.emit_typecheck:
        import os
        contract = args.packet.parent / "export-contract"
        relative = os.path.relpath(contract, args.emit_typecheck.parent).replace(os.sep, "/")
        if not relative.startswith("."):
            relative = "./" + relative
        args.emit_typecheck.parent.mkdir(parents=True, exist_ok=True)
        args.emit_typecheck.write_text('import type { UIExport } from "' + relative + '";\nconst packet = '
                                      + json.dumps(packet, ensure_ascii=False) + ' satisfies UIExport;\nvoid packet;\n')
    if args.receipt:
        args.receipt.parent.mkdir(parents=True, exist_ok=True)
        args.receipt.write_text(json.dumps(result, sort_keys=True, indent=2) + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
