"""Validate the shipped snapshot without a database, network, or application."""
import argparse
import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit


def pointer(value, path):
    for part in path.split("/")[1:]:
        part = part.replace("~1", "/").replace("~0", "~")
        value = value[int(part)] if isinstance(value, list) else value[part]
    return value


def validate(data, local=None):
    assert data["schemaVersion"] == "ui-grounding.v1"
    records = data["provenanceRecords"]
    refs = 0

    def walk(value):
        nonlocal refs
        if isinstance(value, dict):
            if "record" in value and "path" in value:
                pointer(records[value["record"]]["fields"], value["path"])
                refs += 1
            for key, item in value.items():
                assert key not in {"access_token", "api_key", "cookie", "authorization"}
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)
        elif isinstance(value, str) and value.startswith(("http://", "https://")):
            url = urlsplit(value)
            assert url.hostname and not url.username and not url.password
            assert url.hostname not in {"localhost", "127.0.0.1", "169.254.169.254"}

    walk(data)
    for r in records.values():
        raw = json.dumps(r["fields"], sort_keys=True, ensure_ascii=False).encode()
        assert hashlib.sha256(raw).hexdigest() == r["sha256"]
    for collection in ("entities", "concepts", "works", "events", "sources", "documents", "documentVersions", "relationships", "activities"):
        for key, value in data[collection].items():
            assert key == value["id"] and value["provenance"]
    for entity in data["entities"].values():
        for field in ("id", "name", "kind"):
            origin = entity["provenance"][field][0]
            assert entity[field] == pointer(records[origin["record"]]["fields"], origin["path"])
        directory = [pointer(records[r["record"]]["fields"], r["path"]) for r in entity["provenance"]["directoryFields"]]
        assert entity["whyTracked"] == next((r["why"] for r in directory if r.get("why")), None)
        assert entity["directory"]["checkedOn"] == max((r["checked_on"] for r in directory if r.get("checked_on")), default=None)
        assert entity["directory"]["questions"] == [r["open_questions"] for r in directory if r.get("open_questions")]
        channel_origins = {(kind, url.rstrip("/")) for r in directory for kind, url in {"website": r.get("identity_url"), **r.get("channels", {})}.items() if url}
        for channel in entity["channels"]:
            assert (channel["type"], channel["url"].rstrip("/")) in channel_origins
            assert channel["status"] == "unverified" and channel["lastSuccess"] is None
        assert all(entity[field] is None for field in ("portrait", "currentRole", "currentOrganization"))
        assert not entity["careerTimeline"] and not entity["education"]
        assert set(entity["conceptIds"]) <= data["concepts"].keys()
        assert set(entity["recommendedWorkIds"]) <= data["works"].keys()
        assert set(entity["eventIds"]) <= data["events"].keys()
    nodes = {**data["entities"], **data["concepts"], **data["works"]}
    for edge in data["relationships"].values():
        assert edge["fromId"] in data["entities"] and edge["toId"] in nodes
        assert edge["kind"] == "similarity"
        target = nodes[edge["toId"]]
        origins = [pointer(records[r["record"]]["fields"], r["path"]) for r in edge["provenance"]]
        if edge["basis"] == "directory_topic":
            assert all(" ".join(o.split()).casefold() == target["name"].casefold() for o in origins)
        else:
            assert edge["basis"] == "recommended_reading"
            # Source URLs may have a trailing slash removed by the existing normalizer.
            assert all((o["url"] if isinstance(o, dict) else o).rstrip("/") == target["url"].rstrip("/") for o in origins)
    for case in data["scenarios"]["graphs"]:
        assert len(case["nodeIds"]) == len(set(case["nodeIds"]))
        assert set(case["nodeIds"]) <= nodes.keys()
        reached = {case["rootId"]}
        edges = [data["relationships"][i] for i in case["relationshipIds"]]
        for _ in case["nodeIds"]:
            for edge in edges:
                assert {edge["fromId"], edge["toId"]} <= set(case["nodeIds"])
                if {edge["fromId"], edge["toId"]} & reached:
                    reached |= {edge["fromId"], edge["toId"]}
        assert reached == set(case["nodeIds"])
    sizes = [len(c["nodeIds"]) for c in data["scenarios"]["graphs"]]
    assert 5 <= sizes[0] <= 7 and 10 <= sizes[1] <= 15 and sizes[2] > sizes[1]
    for event in data["events"].values():
        for field, origins in event["provenance"].items():
            assert event[field] == pointer(records[origins[0]["record"]]["fields"], origins[0]["path"])
        assert event["documentId"] in data["documents"]
        version = data["documentVersions"][event["versionId"]]
        assert version["documentId"] == event["documentId"]
        assert event["timeBasis"] == ("published" if event["publishedAt"] else "captured")
        assert event["analysis"] is None and event["evidenceStatus"] == "unavailable"
        assert not event["sourceId"] or event["sourceId"] in data["sources"]
        assert all(e["id"] in data["entities"] for e in event["entities"])
    timeline = data["scenarios"]["timeline"]
    times = [(data["events"][i]["capturedAt"], i) for i in timeline["archiveEventIds"]]
    assert times == sorted(times, reverse=True) and timeline["datesShifted"] is False
    assert not data["evidence"] and not data["annotations"]
    assert data["scenarios"]["sameNamePair"]["status"] == "unavailable"
    for version in data["documentVersions"].values():
        assert version["body"] is None
        assert len(version["excerpt"]) <= min(240, version["bodyCharacters"])
        assert version["bodyHash"] == version["bodyLocator"]["sha256"]
    if local:
        assert local["distribution"] == "local_only_do_not_upload_without_rights_review"
        for vid, doc in local["documents"].items():
            version = data["documentVersions"][vid]
            assert hashlib.sha256(doc["body"].encode()).hexdigest() == version["bodyHash"] == doc["bodyHash"]
            assert version["excerpt"] == doc["body"][:240]
            assert len(doc["body"]) == version["bodyCharacters"]
    return {"status": "passed", "provenanceReferencesChecked": refs, "graphNodeCounts": sizes, "events": len(data["events"]), "localBodiesChecked": len(local["documents"]) if local else 0}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--fixtures", type=Path, default=Path(__file__).with_name("fixtures.json"))
    parser.add_argument("--local-readers", type=Path)
    parser.add_argument("--receipt", type=Path)
    args = parser.parse_args()
    result = validate(json.loads(args.fixtures.read_text()), json.loads(args.local_readers.read_text()) if args.local_readers else None)
    output = json.dumps(result, indent=2) + "\n"
    if args.receipt:
        args.receipt.parent.mkdir(parents=True, exist_ok=True)
        args.receipt.write_text(output)
    print(output, end="")
