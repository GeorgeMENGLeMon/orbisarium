"""Portable design exports from reviewed inputs; no runtime DB/network/capture."""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import sys
import tempfile
from collections import defaultdict, deque
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(HERE))

from build_fixtures import add_record, assertion, date, pointer, ref, snapshot
from getinfo.research_slice.demo import open_slice
from getinfo.research_slice.read import ReadModels

AS_OF = "2026-10-06T00:00:00+00:00"
PREPARED_ON = "2026-10-06"
EXPORT_VERSION = "ui-fixture-export.v0.1"
TABLES = ("entities", "trackedEntities", "assertions", "temporalFacts", "relations", "signals",
          "evidence", "questionRevisions", "answers", "questions", "threads")
INPUTS = (HERE / "grounded.json", HERE / "synthetic.json", HERE.parent / "fixtures.json")


def serialize(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()


def walk(value):
    yield value
    if isinstance(value, dict):
        for key, child in value.items():
            if key != "provenanceRecords":
                yield from walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from walk(child)


def reference_closure(bundle, roots):
    """Keep normalized records, including revision/evidence backreferences, once."""
    index = defaultdict(list)
    for table in TABLES:
        for key in bundle[table]:
            index[key].append(table)
    selected = {table: set() for table in TABLES}
    queue = deque(roots)
    while queue:
        value = queue.popleft()
        for item in walk(value):
            keys = [item] if isinstance(item, str) else []
            if isinstance(item, dict) and "id" in item and "revision" in item:
                keys.append(f'{item["id"]}@{item["revision"]}')
            for key in keys:
                for table in index.get(key, []):
                    if key not in selected[table]:
                        selected[table].add(key)
                        queue.append(bundle[table][key])
    out = copy.deepcopy(bundle)
    for table in TABLES:
        out[table] = {key: copy.deepcopy(bundle[table][key]) for key in sorted(selected[table])}
    out["monitoringCases"] = []
    return out


def prune_provenance(dataset):
    records = dataset["models"]["provenanceRecords"]
    required = {v["record"] for v in walk(dataset) if isinstance(v, dict) and "record" in v and "path" in v}
    dataset["models"]["provenanceRecords"] = {key: records[key] for key in sorted(required)}


def grounded_dataset(original, base):
    searches = [copy.deepcopy(original["searches"][0])]
    graphs = [copy.deepcopy(g) for g in original["neighborhoods"]
              if g["id"] in ("graph-strict-default", "graph-small-catalogue", "graph-react-primary")]
    # Sort by observed time, not by export date; keep real roles/state unchanged.
    bound = sorted((s for s in original["signals"].values() if s["involvedObjects"]),
                   key=lambda s: (s["observedAt"]["value"], s["id"]), reverse=True)[:3]
    unbound = sorted((s for s in original["signals"].values() if not s["involvedObjects"]),
                     key=lambda s: s["id"])[:1]
    roots = ["atlas_person_tri_dao", "person_lilian_weng", "org_anthropic", searches, graphs, bound, unbound]
    roots.extend(r for r in original["relations"].values()
                 if r["from"]["id"] in ("atlas_person_tri_dao", "fixture_work_arxiv_2210_03629"))
    models = reference_closure(original, roots)
    models.update(searches=searches, neighborhoods=graphs, scenarios=[])
    for graph in graphs:
        for node in graph["nodes"]:
            for context in node["relationContext"]:
                context["epistemicCategory"] = models["relations"][context["relationId"]]["epistemicCategory"]
    documents, versions, representations, repository_docs = {}, {}, {}, {}
    for signal in models["signals"].values():
        document = copy.deepcopy(base["documents"][signal["documentId"]])
        version = copy.deepcopy(base["documentVersions"][signal["documentVersionId"]])
        # The earlier audited DTO is the source of this rights-reviewed excerpt,
        # not a newly read body or an inferred relation to a researcher.
        key = "export_input:document_version:" + version["id"]
        add_record(models, key, "audited_document_version_export", version["id"], copy.deepcopy(version))
        version["provenance"].append(pointer(key, "/excerpt"))
        documents[document["id"]], versions[version["id"]] = document, version
        rid = version["representationId"]
        representations[rid] = pointer("source_document_representations_v2:" + rid, "")
    for entity in models["entities"].values():
        if entity["ref"]["kind"] == "document":
            repository_docs[entity["ref"]["id"]] = entity["provenance"]["/displayName"][0].copy()
            repository_docs[entity["ref"]["id"]]["path"] = "/text"
    dataset = {"label": "GROUNDED", "models": models, "documents": documents, "documentVersions": versions,
               "representations": representations, "repositoryDocuments": repository_docs,
               "bodyAvailability": "audited_excerpts_only_full_bodies_intentionally_omitted"}
    prune_provenance(dataset)
    return dataset


def synthetic_seed(original):
    bundle = copy.deepcopy(original)
    record_key = "synthetic:design-person-network-profiles"
    case_id = "fixture_design_person_network_profiles"
    fields = {
        "disclaimer": "Entirely fictional UI validation story. No real identity, provider profile, appointment or capture.",
        "collaboratorName": "Example Collaborator C", "organizationName": "Example Research Organization C",
        "profiles": [{"type": t, "url": "https://example.invalid/design-person-a/" + t,
                      "captureStatus": "unverified", "lastSuccess": None}
                     for t in ("homepage", "scholar", "github", "linkedin")],
        "observedOn": "2026-10-05", "organizationStart": "2026-09-01",
        "statements": {
            "authored": "In this fictional story Example Researcher A authored Example Adaptive Search Study.",
            "uses_method": "In this fictional story Example Researcher A uses Example Search Budget Method.",
            "collaborates_with": "In this fictional story Example Researcher A collaborates with Example Collaborator C.",
            "affiliated_with": "In this fictional story Example Researcher A is at Example Research Organization C as of 2026-10-05, since 2026-09-01.",
        },
    }
    fields["researchDirectionRefs"] = [ref("fixture_concept_a", "concept")]
    fields["recommendedWorkRefs"] = [ref("fixture_work_a", "work")]
    fields["relationships"] = {
        predicate: {"subject": ref("fixture_person_a", "person"), "predicate": predicate,
                    "object": {"kind": "reference", "ref": obj}, "observedAt": date(fields["observedOn"])}
        for predicate, obj in (("authored", ref("fixture_work_a", "work")),
                               ("uses_method", ref("fixture_concept_a", "concept")),
                               ("collaborates_with", ref("fixture_person_c", "person")),
                               ("affiliated_with", ref("fixture_organization_c", "organization")))
    }
    add_record(bundle, record_key, "synthetic_case", case_id, fields)
    origin = "synthetic_contract_case"
    person = bundle["entities"]["fixture_person_a"]
    person["canonicalUrl"] = fields["profiles"][0]["url"]
    person["sourceChannels"] = copy.deepcopy(fields["profiles"])
    person["researchDirectionRefs"] = copy.deepcopy(fields["researchDirectionRefs"])
    person["recommendedWorkRefs"] = copy.deepcopy(fields["recommendedWorkRefs"])
    person["provenance"].update({"/canonicalUrl": [pointer(record_key, "/profiles/0/url")],
                                  "/sourceChannels": [pointer(record_key, "/profiles")],
                                  "/researchDirectionRefs": [pointer(record_key, "/researchDirectionRefs")],
                                  "/recommendedWorkRefs": [pointer(record_key, "/recommendedWorkRefs")]})
    for id_, kind, field in (("fixture_person_c", "person", "collaboratorName"),
                             ("fixture_organization_c", "organization", "organizationName")):
        value = snapshot(ref(id_, kind), fields[field], None, origin,
                         {"/displayName": [pointer(record_key, "/" + field)]})
        value.update(identityState="resolved", tracking="not_tracked")
        bundle["entities"][id_] = value
    for predicate, object_ref in (("authored", ref("fixture_work_a", "work")),
                                  ("uses_method", ref("fixture_concept_a", "concept")),
                                  ("collaborates_with", ref("fixture_person_c", "person")),
                                  ("affiliated_with", ref("fixture_organization_c", "organization"))):
        id_ = "fixture_design_" + predicate
        evidence_id = id_ + "_evidence"
        p = [pointer(record_key, "/statements/" + predicate)]
        value = assertion(id_, person["ref"], predicate, object_ref, "factual", "supported", "fictional_case",
                          "Explicit fictional statement only; not a real-world relationship", origin,
                          {"/" + field: [pointer(record_key, "/relationships/" + predicate + "/" + field)]
                           for field in ("subject", "predicate", "object", "observedAt")})
        value["observedAt"] = date(fields["observedOn"])
        value["verification"]["assessedOn"] = date(fields["observedOn"])
        value["evidenceIds"] = [evidence_id]
        if predicate == "affiliated_with":
            value.update(validFrom=date(fields["organizationStart"]), intervalConvention="half_open",
                         qualifiers={"currentBasis": "Fictional explicit current-appointment statement at the specified observation date"})
            value["provenance"]["/validFrom"] = [pointer(record_key, "/organizationStart")]
        bundle["assertions"][id_ + "@1"] = value
        bundle["evidence"][evidence_id] = {
            "id": evidence_id, "source": {"kind": "synthetic", "caseId": case_id},
            "quote": fields["statements"][predicate], "scope": "Fictional design case only",
            "uses": [{"target": {"id": id_, "revision": 1, "kind": "assertion"},
                      "polarity": "supports", "scope": "Only the specified fictional relationship"}],
            "limitations": [fields["disclaimer"]], "origin": origin, "provenance": {"/quote": p},
        }
    return bundle


def synthetic_dataset(original):
    seed = synthetic_seed(original)
    # Reuse the frozen read adapter in an isolated disposable store. Import only:
    # no track/capture/compare/verify commands and no default Workbench DB path.
    with tempfile.TemporaryDirectory(prefix="getinfo-design-export-") as root:
        service = open_slice(Path(root), "synthetic", clock=lambda: AS_OF)
        try:
            service.import_bundle(seed)
            read = ReadModels(service)
            models = copy.deepcopy(seed)
            models["preparedOn"] = PREPARED_ON
            models["entities"] = {id_: read.snapshot(id_, AS_OF) for id_ in sorted(seed["entities"])}
            models["assertions"] = {f'{a["id"]}@{a["revision"]}': a for a in read.assertions(AS_OF)}
            models["temporalFacts"] = {key: copy.deepcopy(a) for key, a in models["assertions"].items()
                                       if a["epistemicCategory"] == "factual"}
            models["relations"] = {r["id"]: r for r in read.relations(AS_OF, include_history=True)}
            models["questions"] = {id_: read.question(id_) for id_ in seed["questions"]}
            # Seed thread references remain fixture references, not temp DB identity.
            models["threads"] = copy.deepcopy(seed["threads"])
            models["searches"], models["monitoringCases"], models["scenarios"] = [], [], []
            models["neighborhoods"] = []
            for id_, options in (("design-person-default", {}), ("design-person-history", {"include_history": True}),
                                 ("design-hypothesis-opt-in", {"include_hypotheses": True})):
                center = "fixture_work_a" if "hypothesis" in id_ else "fixture_person_a"
                graph = read.neighborhood(center, AS_OF, **options)
                graph["id"] = id_
                models["neighborhoods"].append(graph)
        finally:
            service.journal.connection.close()
    dataset = {"label": "SYNTHETIC", "models": models, "documents": {}, "documentVersions": {},
               "representations": {}, "repositoryDocuments": {},
               "bodyAvailability": "audited_excerpts_only_full_bodies_intentionally_omitted"}
    prune_provenance(dataset)
    return dataset


def build_export():
    grounded, synthetic, base = [json.loads(p.read_text()) for p in INPUTS]
    datasets = {"grounded": grounded_dataset(grounded, base), "synthetic": synthetic_dataset(synthetic)}
    for dataset in datasets.values():
        m = dataset["models"]
        dataset["views"] = {
            "entitySnapshots": list(m["entities"]), "searchResponses": [s["id"] for s in m["searches"]],
            "localNeighborhoods": [g["id"] for g in m["neighborhoods"]], "researchQuestions": list(m["questions"]),
            "researchThreads": list(m["threads"]), "signals": list(m["signals"]),
        }
    return {
        "exportVersion": EXPORT_VERSION, "contractVersion": "ui-read.v0.1", "preparedOn": PREPARED_ON,
        "projectionAsOf": AS_OF,
        "inputs": [{"path": str(p.relative_to(ROOT)), "sha256": hashlib.sha256(p.read_bytes()).hexdigest()} for p in INPUTS],
        "datasets": datasets,
        "cases": [
            {"id": "rich-grounded-directory", "dataset": "grounded", "view": "entitySnapshots", "idRef": "atlas_person_tri_dao"},
            {"id": "sparse-grounded-person", "dataset": "grounded", "view": "entitySnapshots", "idRef": "person_lilian_weng"},
            {"id": "react-search", "dataset": "grounded", "view": "searchResponses", "idRef": grounded["searches"][0]["id"]},
            {"id": "bound-signals", "dataset": "grounded", "view": "entitySnapshots", "idRef": "org_anthropic"},
            {"id": "rich-fictional-profiles", "dataset": "synthetic", "view": "entitySnapshots", "idRef": "fixture_person_a"},
            {"id": "sparse-fictional-person", "dataset": "synthetic", "view": "entitySnapshots", "idRef": "fixture_person_b"},
            {"id": "four-layers-affiliation-change", "dataset": "synthetic", "view": "localNeighborhoods", "idRef": "design-person-history"},
            {"id": "unresolved-research-question", "dataset": "synthetic", "view": "researchQuestions", "idRef": "fixture_question_a"},
        ],
        "limitations": [
            "GROUNDED and SYNTHETIC resources have separate resolution namespaces; never union them implicitly.",
            "Grounded signals preserve observed/publication dates and source-bound state; they are not verified monitoring changes.",
            "Full source bodies are intentionally omitted. DocumentVersion.bodyStatus describes the original inspected store, not portable body availability.",
            "External URLs are outbound references, not guaranteed reachable or newly verified captures. Canonical/profile coverage with four providers is fictional.",
            "Hypotheses use existing assertion records with research_hypothesis category; no new truth store or ontology classes.",
        ],
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=HERE / "design-handoff/design-handoff.json")
    args = parser.parse_args()
    from validate_ui_export import validate_export
    packet = build_export()
    result = validate_export(packet)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(serialize(packet))
    print(json.dumps({"output": str(args.output), "bytes": args.output.stat().st_size, **result}, indent=2))


if __name__ == "__main__":
    main()
