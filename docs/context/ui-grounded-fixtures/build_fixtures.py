"""Offline, read-only audit/export. Never initialize the Workbench or call APIs.

JSON files are generated audit artifacts, not a new production data model.
Full captured bodies go only to the explicitly supplied, git-ignored local folder.
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import sqlite3
import subprocess
import sys
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(REPO / "src"))
from getinfo.workbench.library import projections  # noqa: E402


def digest(value):
    return hashlib.sha256(value).hexdigest()


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


class Snapshot:
    def __init__(self, path):
        self.conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA query_only=ON")
        self.conn.execute("BEGIN")
        self.object_root = path.parent / "source-objects"
        self.bodies = {}
        self.integrity = []

    @contextmanager
    def connection(self):
        yield self.conn

    def rows(self, table):
        return [dict(r) for r in self.conn.execute(f'SELECT * FROM "{table}"')]

    def read_object(self, row, hash_column):
        path = (self.object_root / row["object_path"]).resolve()
        if not path.is_relative_to(self.object_root.resolve()):
            raise ValueError("Object path escapes the object store")
        data = path.read_bytes()
        if digest(data) != row[hash_column]:
            raise ValueError("Object checksum mismatch: " + row["id"])
        return data

    def inspect_bodies(self, items):
        for item in items:
            v = dict(self.conn.execute("SELECT * FROM source_document_versions_v2 WHERE id=?", (item["version_id"],)).fetchone())
            r = self.conn.execute("SELECT * FROM source_document_representations_v2 WHERE original_version_id=? AND representation_type='clean_markdown' ORDER BY created_at DESC,id DESC LIMIT 1", (v["id"],)).fetchone()
            try:
                self.read_object(v, "content_sha256")
                if r is None:
                    raise ValueError("No clean representation")
                r = dict(r)
                text = self.read_object(r, "representation_sha256").decode("utf-8")
                self.bodies[item["id"]] = (text, v, r)
                self.integrity.append({"eventId": item["id"], "status": "hash_match", "characters": len(text), "bodyHash": digest(text.encode())})
            except (OSError, ValueError) as exc:
                self.integrity.append({"eventId": item["id"], "status": "unavailable", "reason": str(exc)})

    def reader(self, event_id):
        return {"bodyStatus": "available" if event_id in self.bodies else "missing"}


def build(db, observed_on, local_dir):
    local_dir = local_dir.resolve()
    if not local_dir.is_relative_to((REPO / "output").resolve()):
        raise ValueError("Local-only bodies must stay under this repository's ignored output/ directory")
    snapshot = Snapshot(db)
    tables = ["entities", "people", "labs", "organizations", "publications", "projects", "research_topics", "entity_edges", "event_entities", "evidence_spans", "entity_profiles_v2", "entity_profile_claims_v2", "sources", "wb_items", "wb_directory_records", "wb_annotations", "wb_jobs", "wb_source_health", "source_document_records_v2", "source_document_versions_v2", "source_document_representations_v2", "source_passage_anchors_v2"]
    rows = {t: snapshot.rows(t) for t in tables}
    items = rows["wb_items"]
    snapshot.inspect_bodies(items)
    targets, concepts, works = projections(snapshot)
    target_map = {t["id"]: t for t in targets}
    concept_map = {t["id"]: t for t in concepts}
    work_map = {t["id"]: t for t in works}
    all_nodes = {**target_map, **concept_map, **work_map}
    db_entities = {r["id"]: r for r in rows["entities"]}
    directories = {r["record_id"]: {**r, "payload": json.loads(r["payload_json"])} for r in rows["wb_directory_records"]}
    evidence = {}

    def record(table, rid, data):
        key = table + ":" + rid
        if key not in evidence:
            evidence[key] = {"table": table, "recordId": rid, "fields": data,
                             "sha256": digest(json.dumps(data, sort_keys=True, ensure_ascii=False).encode())}
        return key

    def ref(key, path, transform=None):
        out = {"record": key, "path": path}
        if transform:
            out["transform"] = transform
        return out

    def directory_ref(rid, path):
        d = directories[rid]
        key = record("wb_directory_records", rid, {"entity_id": d["entity_id"], "payload": d["payload"]})
        return ref(key, "/payload" + path)

    edges = []
    # These are catalogue associations, not entity_edges facts or learned links.
    for t in targets:
        for c in t["concepts"]:
            bases = [directory_ref(r["id"], "/topics/" + str(i)) for r in t["directory"]["records"] for i, label in enumerate(r.get("topics", [])) if " ".join(label.split()).casefold() == c["name"].casefold()]
            edges.append({"id": "association_" + digest((t["id"] + c["id"]).encode())[:24], "fromId": t["id"], "toId": c["id"], "kind": "similarity", "basis": "directory_topic", "label": "Directory research direction", "provenance": bases})
        for wid in t["workIds"]:
            w = work_map[wid]
            bases = []
            from getinfo.workbench.library import safe_url
            for r in t["directory"]["records"]:
                if safe_url((r.get("artifact") or {}).get("url")) == w["url"]:
                    bases.append(directory_ref(r["id"], "/artifact"))
                bases += [directory_ref(r["id"], "/more/" + str(i)) for i, url in enumerate(r.get("more", [])) if safe_url(url) == w["url"]]
            edges.append({"id": "association_" + digest((t["id"] + wid).encode())[:24], "fromId": t["id"], "toId": wid, "kind": "similarity", "basis": "recommended_reading", "label": "Recommended reading (not authorship)", "provenance": bases})
    neighbors = collections.defaultdict(set)
    for e in edges:
        neighbors[e["fromId"]].add(e["toId"])
        neighbors[e["toId"]].add(e["fromId"])

    def neighborhood(case_id, root, limit, hops):
        ids, queue = [root], collections.deque([(root, 0)])
        while queue and len(ids) < limit:
            current, depth = queue.popleft()
            if depth == hops:
                continue
            for nid in sorted(neighbors[current], key=lambda n: (all_nodes[n]["name"], n)):
                if nid not in ids:
                    ids.append(nid)
                    queue.append((nid, depth + 1))
                if len(ids) == limit:
                    break
        subset = [e for e in edges if e["fromId"] in ids and e["toId"] in ids]
        return {"id": case_id, "rootId": root, "nodeIds": ids, "relationshipIds": [e["id"] for e in subset], "maxHops": hops, "basis": "catalogue_associations_only", "truncated": any(n not in ids for i in ids for n in neighbors[i])}

    graphs = [neighborhood("graph-small", "atlas_person_tri_dao", 7, 1),
              neighborhood("graph-medium", next(c["id"] for c in concepts if c["name"].casefold() == "ai infra"), 15, 2)]
    dense = max((neighborhood("graph-dense", c["id"], 30, 3) for c in concepts), key=lambda g: len(g["nodeIds"]))
    graphs.append(dense)
    people_cases = [{"id": "person-rich", "entityId": "atlas_person_tri_dao", "meaning": "rich directory, not a complete career biography"},
                    {"id": "person-medium", "entityId": "atlas_researcher_percy_liang", "meaning": "identity, one topic, rationale; no works/career"},
                    {"id": "person-sparse", "entityId": "person_lilian_weng", "meaning": "name plus X channel only"},
                    {"id": "identity-resolution-caution", "entityId": "atlas_person_hao_zhang_ucsd", "meaning": "one disambiguation warning; no second grounded same-name identity"}]
    selected = {p["entityId"] for p in people_cases} | {n for g in graphs for n in g["nodeIds"]}
    selected.add(max(targets, key=lambda t: len(t["name"]))["id"])
    selected.add("person_shunyu_yao")
    reader_ids = ["norm_9f6b67e54f883e07", "norm_wb_c4f6b71acc4936ffd81d9a07", "norm_3b194bb0d8131b6d"]
    ordered = sorted(items, key=lambda i: (i["captured_at"], i["id"]), reverse=True)
    event_ids = list(dict.fromkeys([i["id"] for i in ordered[:18]] + reader_ids + [max(items, key=lambda i: len(i["title"]))["id"], max(items, key=lambda i: len(i["source_label"] or ""))["id"]]))
    chosen_events = sorted((i for i in items if i["id"] in event_ids), key=lambda i: (i["captured_at"], i["id"]), reverse=True)
    selected |= {e["id"] for i in chosen_events for e in json.loads(i["entities_json"])}
    # Close profile links without expanding every graph into the entire catalogue.
    for eid in list(selected):
        if eid in target_map:
            selected.update(c["id"] for c in target_map[eid]["concepts"])
            selected.update(target_map[eid]["workIds"])

    bundle = {"schemaVersion": "ui-grounding.v1", "observedOn": observed_on, "timezone": "Asia/Shanghai", "dataClass": "local_record_snapshot_not_live_truth", "entities": {}, "concepts": {}, "works": {}, "events": {}, "sources": {}, "documents": {}, "documentVersions": {}, "relationships": {}, "activities": {}, "evidence": [], "annotations": [], "scenarios": {"people": people_cases, "graphs": graphs}}
    for eid in sorted(selected & target_map.keys()):
        t, raw = target_map[eid], db_entities[eid]
        er = record("entities", eid, {k: raw[k] for k in ("id", "display_name", "entity_type", "canonical_url", "status")})
        drs = [directory_ref(r["id"], "") for r in t["directory"]["records"]]
        bundle["entities"][eid] = {"id": eid, "name": t["name"], "kind": t["kind"], "canonicalUrl": t["canonicalUrl"], "whyTracked": t["whyTracked"], "channels": t["channels"], "conceptIds": [c["id"] for c in t["concepts"]], "recommendedWorkIds": t["workIds"], "directory": {k: v for k, v in t["directory"].items() if k != "records"}, "portrait": None, "currentRole": None, "currentOrganization": None, "careerTimeline": [], "education": [], "eventIds": [i["id"] for i in chosen_events if any(e["id"] == eid for e in json.loads(i["entities_json"]))], "activityCount": t["activityCount"], "provenance": {"id": [ref(er, "/id")], "name": [ref(er, "/display_name")], "kind": [ref(er, "/entity_type")], "canonicalUrl": [ref(er, "/canonical_url", "safe_url")], "directoryFields": drs}, "missing": ["portrait", "currentRole", "currentOrganization", "careerTimeline", "education"]}
    for cid in sorted(selected & concept_map.keys()):
        c = concept_map[cid]
        bases = [p for e in edges if e["toId"] == cid for p in e["provenance"]]
        bundle["concepts"][cid] = {"id": cid, "name": c["name"], "basis": "directory_topic", "targetIds": [t for t in c["targetIds"] if t in bundle["entities"]], "totalTargetCount": c["targetCount"], "provenance": bases}
    for wid in sorted(selected & work_map.keys()):
        w = work_map[wid]
        bundle["works"][wid] = {"id": wid, "name": w["name"], "url": w["url"], "workType": w["workType"], "relation": "recommended_reading", "targetIds": [t for t in w["targetIds"] if t in bundle["entities"]], "authors": None, "publishedAt": None, "reviews": w["reviews"], "provenance": [p for e in edges if e["toId"] == wid for p in e["provenance"]]}
    for e in edges:
        if e["fromId"] in selected and e["toId"] in selected:
            bundle["relationships"][e["id"]] = e

    source_rows = {r["id"]: r for r in rows["sources"]}
    docs = {r["id"]: r for r in rows["source_document_records_v2"]}
    health = {r["source_id"]: r for r in rows["wb_source_health"]}
    for item in chosen_events:
        raw = {k: v for k, v in item.items() if k not in ("entities_json", "analysis_json")}
        raw["entities"] = json.loads(item["entities_json"])
        ir = record("wb_items", item["id"], raw)
        mapping = {"id": "id", "title": "title", "author": "author", "url": "url", "sourceId": "source_id", "sourceLabel": "source_label", "documentId": "document_id", "versionId": "version_id", "publishedAt": "published_at", "capturedAt": "captured_at", "origin": "origin", "entities": "entities"}
        event = {k: raw[v] for k, v in mapping.items()}
        event.update(timeBasis="published" if item["published_at"] else "captured", analysis=None, evidenceStatus="unavailable", provenance={k: [ref(ir, "/" + v)] for k, v in mapping.items()})
        event["auditWarnings"] = {
            "norm_3b194bb0d8131b6d": ["Author biography was stored as the article body; extraction-quality review required."],
            "norm_690351a2fa7c8fc5": ["Title contains navigation/social/privacy-control text; do not treat the length as editorial intent."],
        }.get(item["id"], [])
        bundle["events"][item["id"]] = event
        sid = item["source_id"]
        if sid and sid not in bundle["sources"]:
            s = source_rows.get(sid)
            sr = record("sources", sid, {k: s[k] for k in ("id", "name", "type", "platform", "status", "collector")}) if s else None
            h = health.get(sid)
            hr = record("wb_source_health", sid, {k: h[k] for k in ("source_id", "status", "last_success", "last_attempt")}) if h else None
            bundle["sources"][sid] = {"id": sid, "name": s["name"] if s else item["source_label"], "kind": s["type"] if s else None, "health": evidence[hr]["fields"] if hr else None, "provenance": [ref(sr, "")] if sr else [ref(ir, "/source_label")]}
            if hr:
                bundle["sources"][sid]["provenance"].append(ref(hr, ""))
        d = docs[item["document_id"]]
        if d["privacy_scope"] != "public":
            raise ValueError("Selected document is not public; review selection before exporting")
        dr = record("source_document_records_v2", d["id"], {k: d[k] for k in ("id", "canonical_url", "title", "author", "publisher", "privacy_scope", "rights_basis")})
        bundle["documents"][d["id"]] = {"id": d["id"], "canonicalUrl": d["canonical_url"], "privacyScope": d["privacy_scope"], "rightsBasis": d["rights_basis"], "provenance": [ref(dr, "")]}
        if item["id"] in snapshot.bodies:
            body, v, rep = snapshot.bodies[item["id"]]
            vr = record("source_document_versions_v2", v["id"], {k: v[k] for k in ("id", "document_id", "version_number", "content_sha256", "captured_at", "content_type", "byte_count")})
            rr = record("source_document_representations_v2", rep["id"], {k: rep[k] for k in ("id", "document_id", "original_version_id", "representation_sha256", "representation_type", "cleaner_version")})
            bundle["documentVersions"][v["id"]] = {"id": v["id"], "documentId": d["id"], "versionNumber": v["version_number"], "contentHash": v["content_sha256"], "bodyHash": digest(body.encode()), "representationId": rep["id"], "bodyCharacters": len(body), "bodyStatus": "available_locally", "excerpt": body[:240], "excerptRange": {"start": 0, "end": min(240, len(body)), "unit": "unicode_code_points"}, "body": None, "omissionReason": "rights_private_review_required", "provenance": [ref(vr, ""), ref(rr, "")], "bodyLocator": {"representationId": rep["id"], "sha256": rep["representation_sha256"]}}
    for job in rows["wb_jobs"]:
        fields = {k: job[k] for k in ("id", "kind", "status", "created_at", "updated_at")}
        jr = record("wb_jobs", job["id"], fields)
        bundle["activities"][job["id"]] = {**fields, "meaning": "local_acquisition_job_not_research_news", "provenance": [ref(jr, "")]}

    local = {"schemaVersion": "ui-grounding.reader-local.v1", "distribution": "local_only_do_not_upload_without_rights_review", "documents": {}}
    for eid in reader_ids:
        body, v, rep = snapshot.bodies[eid]
        local["documents"][v["id"]] = {"eventId": eid, "versionId": v["id"], "representationId": rep["id"], "bodyHash": digest(body.encode()), "body": body, "format": "untrusted_markdown"}
    bundle["scenarios"]["readers"] = [{"id": "reader-short", "eventId": reader_ids[0], "characters": len(snapshot.bodies[reader_ids[0]][0])}, {"id": "reader-long", "eventId": reader_ids[1], "characters": len(snapshot.bodies[reader_ids[1]][0])}, {"id": "reader-extraction-warning", "eventId": reader_ids[2], "reason": "Captured text is an author bio, not the titled article"}, {"id": "reader-with-evidence-or-annotation", "status": "unavailable", "reason": "Zero real evidence_spans and wb_annotations; no success fixture invented"}]
    tz = ZoneInfo("Asia/Shanghai")
    def local_day(value):
        return datetime.fromisoformat(value).astimezone(tz).date().isoformat()
    end = datetime.fromisoformat(observed_on).date()
    start = end - timedelta(days=2)
    bundle["scenarios"]["timeline"] = {"order": "capturedAt descending, id descending; audit scenario order", "archiveEventIds": [i["id"] for i in chosen_events], "currentWindow": {"startDay": str(start), "endDay": str(end), "eventIds": [i["id"] for i in items if str(start) <= local_day(i["captured_at"]) <= str(end)]}, "datesShifted": False, "userReadState": "not_exported"}

    name_groups = collections.defaultdict(list)
    for e in rows["entities"]:
        name_groups[" ".join(e["display_name"].split()).casefold()].append(e["id"])
    url_groups = collections.defaultdict(list)
    for e in rows["entities"]:
        if e["canonical_url"]:
            url_groups[e["canonical_url"]].append(e["id"])
    def longest(data, field, id_field="id"):
        return [{"id": r[id_field], "value": r[field], "characters": len(r[field] or ""), "longestToken": max((len(w) for w in (r[field] or "").split()), default=0)} for r in sorted(data, key=lambda r: len(r[field] or ""), reverse=True)[:5]]
    density = {"observedOn": observed_on, "counts": {t: len(r) for t, r in rows.items()}, "projections": {"targets": len(targets), "concepts": len(concepts), "works": len(works), "associationEdges": len(edges)}, "entityKinds": dict(collections.Counter(e["entity_type"] for e in rows["entities"])), "captureDaysShanghai": dict(collections.Counter(local_day(i["captured_at"]) for i in items)), "missing": {"eventAuthor": sum(not i["author"] for i in items), "eventPublishedAt": sum(not i["published_at"] for i in items), "eventEntities": sum(not json.loads(i["entities_json"]) for i in items), "eventAnalysis": sum(not i["analysis_json"] for i in items), "targetCanonicalUrl": sum(not t["canonicalUrl"] for t in targets), "targetTopics": sum(not t["concepts"] for t in targets), "targetWorks": sum(not t["workIds"] for t in targets), "targetLocalActivity": sum(not t["activityCount"] for t in targets)}, "longestEntityNames": longest(rows["entities"], "display_name"), "longestEventTitles": longest(items, "title"), "longestEventSourceLabels": longest(items, "source_label"), "longestSourceNames": longest(rows["sources"], "name"), "duplicateNormalizedNames": {n: ids for n, ids in name_groups.items() if len(ids) > 1}, "profiles": [{"id": t["id"], "name": t["name"], "channels": len(t["channels"]), "concepts": len(t["concepts"]), "works": len(t["workIds"]), "questions": len(t["directory"]["questions"]), "events": t["activityCount"]} for t in targets], "graphDegrees": [{"id": n, "name": all_nodes[n]["name"], "degree": len(v)} for n, v in sorted(neighbors.items(), key=lambda x: (-len(x[1]), x[0]))], "relationshipLabels": [{"text": label, "characters": len(label), "basis": "export_vocabulary_not_database_edge"} for label in sorted({e["label"] for e in edges})], "bodyIntegrity": snapshot.integrity, "migrationVersions": [r[0] for r in snapshot.conn.execute("SELECT version FROM schema_migrations ORDER BY version")]}
    density["sharedIdentityUrls"] = {url: ids for url, ids in url_groups.items() if len(ids) > 1}
    used = set()
    def find_refs(obj):
        if isinstance(obj, dict):
            if "record" in obj and "path" in obj:
                used.add(obj["record"])
            for value in obj.values():
                find_refs(value)
        elif isinstance(obj, list):
            for value in obj:
                find_refs(value)
    find_refs(bundle)
    bundle["provenanceRecords"] = {k: evidence[k] for k in sorted(used)}
    bundle["repositoryRevision"] = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO, text=True).strip()
    bundle["scenarios"]["sameNamePair"] = {"status": "unavailable", "reason": "No duplicate normalized display names in this snapshot; a caution record is not a pair"}
    # Fail closed on empty-evidence assumptions instead of exporting future private notes.
    assert not rows["evidence_spans"] and not rows["wb_annotations"], "New evidence/annotations require explicit public-field review before re-export"
    snapshot.conn.rollback()
    snapshot.conn.close()
    write_json(HERE / "fixtures.json", bundle)
    write_json(HERE / "density-audit.json", density)
    write_json(local_dir / "reader-bodies.local.json", local)
    print(json.dumps({"entities": len(bundle["entities"]), "concepts": len(bundle["concepts"]), "works": len(bundle["works"]), "events": len(bundle["events"]), "graphs": [(g["id"], len(g["nodeIds"])) for g in graphs], "localBodies": len(local["documents"]), "integrityFailures": sum(i["status"] != "hash_match" for i in snapshot.integrity)}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--observed-on", required=True)
    parser.add_argument("--local-dir", type=Path, default=REPO / "output/ui-data-grounding")
    args = parser.parse_args()
    build(args.db, args.observed_on, args.local_dir)
