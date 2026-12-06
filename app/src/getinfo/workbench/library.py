"""Local, provenance-preserving directory import and read-only Library projections.

Directory records map onto existing entities. Topic/reading associations are not
authorship, employment, or corroboration edges and never change collector state.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from filelock import FileLock

from getinfo.sources.identity import canonicalize_url
from getinfo.utils import utc_now

SCHEMA = """
CREATE TABLE IF NOT EXISTS wb_directory_records (
 record_id TEXT PRIMARY KEY, entity_id TEXT NOT NULL REFERENCES entities(id),
 payload_json TEXT NOT NULL, imported_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS wb_directory_entity ON wb_directory_records(entity_id);
"""
KINDS = {
    "researcher": "person", "neo_lab": "lab", "big_lab_team": "team",
    "university_group": "research_group", "independent_entry": "organization",
}
LAB_KINDS = {"lab", "team", "research_group", "organization", "institute", "department"}
CHANNELS = ("website", "research", "x", "papers", "github", "talks", "opportunities")
# These are identity mappings between the existing Workbench and Lab Radar, not
# URL/name heuristics. Specific teams elsewhere in the catalogue remain distinct.
SEED_ENTITIES = {
    "src_openai_research": ("org_openai", "OpenAI", "organization"),
    "src_anthropic_research": ("org_anthropic", "Anthropic", "organization"),
    "src_deepmind_research_radar": ("org_google_deepmind", "Google DeepMind", "organization"),
    "src_mit_csail_events_radar": ("lab_mit_csail_events_radar", "MIT CSAIL", "lab"),
    "src_fai_seminar": ("lab_fai_seminar", "FAI Seminar", "seminar"),
    "src_cmu_ml_research": ("lab_cmu_ml_research", "CMU Machine Learning Department", "department"),
}
INDEPENDENT_KINDS = {
    "BigScience Workshop": "community", "Data Provenance Initiative": "project",
    "UK AI Security Institute": "institute", "AI Now Institute": "institute",
}


def normalize(text):
    return " ".join(str(text).split()).casefold()


def key(prefix, value):
    return prefix + hashlib.sha256(value.encode()).hexdigest()[:24]


def safe_url(value):
    if not isinstance(value, str):
        return None
    try:
        parts = urlsplit(value.strip())
        if parts.scheme not in ("https", "http") or not parts.hostname or parts.username or parts.password:
            return None
        return canonicalize_url(value.strip())
    except ValueError:
        return None


def load_records(repo_root: Path):
    people = json.loads((repo_root / "config/people-registry.yaml").read_text())["people"]
    records = []
    for person in people:
        handle = person.get("handles", {}).get("x")
        url = f"https://x.com/{handle}" if handle else None
        records.append({
            "id": person["id"], "name": person["display_name"],
            "kind": "organization" if person["id"] == "person_dair_ai" else "person",
            "identity_url": None, "channels": {"x": url}, "topics": [],
            "status": person.get("status", "candidate"), "why": person.get("watch_reason"),
            "open_questions": person.get("notes"), "origin": "config/people-registry.yaml",
            "classificationNote": "Legacy person ID retained; DAIR.AI is an organization." if person["id"] == "person_dair_ai" else None,
        })
    config = json.loads((repo_root / "config/source-universe.yaml").read_text())
    for domain in config["domains"]:
        for family in domain.get("families", []):
            if family["id"] not in {"lab_radar_frontier_core", "lab_radar_emerging_core", "lab_radar_academic_public"}:
                continue
            for seed in family["seed_sources"]:
                eid, name, kind = SEED_ENTITIES.get(seed["id"], ("lab_" + seed["id"].removeprefix("src_"), seed["name"], "lab"))
                records.append({
                    "id": "lab_" + seed["id"].removeprefix("src_"), "entity_id": eid,
                    "name": name, "kind": kind, "identity_url": seed["url"],
                    "channels": {"research": seed["url"]}, "topics": [], "status": "candidate",
                    "why": f"P0 Lab Radar directory: {family['title']}.",
                    "origin": "config/source-universe.yaml", "source_id": seed["id"],
                    "open_questions": "Research directions, identity and channels need further review.",
                })
    path = repo_root / "docs/research/source-atlas/catalog.jsonl"
    for line in path.read_text().splitlines():
        if line.strip():
            records.append({**json.loads(line), "origin": "docs/research/source-atlas/catalog.jsonl"})
    return records


def canonical_kind(record):
    if record["id"] == "person_dair_ai":
        return "organization"
    return INDEPENDENT_KINDS.get(record["name"], KINDS.get(record["kind"], record["kind"]))


def import_records(store, *, records=None, repo_root=None):
    records = list(records) if records is not None else load_records(Path(repo_root))
    receipt = {"inputCount": len(records), "added": [], "reused": [], "conflicts": [], "missing": [], "at": utc_now()}
    with FileLock(str(store.root / "library-import.lock"), timeout=10):
        folder = store.root / "library-imports" / uuid.uuid4().hex
        folder.mkdir(parents=True, mode=0o700)
        backup = folder / "before.sqlite"
        with store.connection() as source, sqlite3.connect(backup) as target:
            source.backup(target)
        receipt["backupPath"] = str(backup)
        with store.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            for raw in records:
                rid, name = raw.get("id"), raw.get("name")
                if not rid or not name or not raw.get("kind"):
                    receipt["conflicts"].append({"recordId": rid, "reason": "Missing stable ID, name or type."})
                    continue
                kind, url = canonical_kind(raw), safe_url(raw.get("identity_url"))
                channels = {k: safe_url(v) for k, v in raw.get("channels", {}).items()}
                record = {**raw, "identity_url": url, "channels": channels, "auto_capture": "unverified"}
                mapping = conn.execute("SELECT * FROM wb_directory_records WHERE record_id=?", (rid,)).fetchone()
                eid = mapping["entity_id"] if mapping else raw.get("entity_id", rid)
                old = conn.execute("SELECT * FROM entities WHERE id=?", (eid,)).fetchone()
                if mapping:
                    previous = json.loads(mapping["payload_json"])
                    same_identity_url = bool(url) and safe_url(previous.get("identity_url")) == url
                    identity_changed = normalize(previous["name"]) != normalize(name) and not same_identity_url
                    type_changed = canonical_kind(previous) != kind
                    if identity_changed or type_changed:
                        receipt["conflicts"].append({"recordId": rid, "reason": "Stable ID has conflicting identity or type."})
                        continue
                if old and old["entity_type"] != kind and rid != "person_dair_ai":
                    receipt["conflicts"].append({"recordId": rid, "reason": "Existing entity has a different type."})
                    continue
                if old and not mapping and normalize(old["display_name"]) != normalize(name):
                    receipt["conflicts"].append({"recordId": rid, "reason": "Existing entity ID has a different name."})
                    continue
                if not old and url:
                    matches = [e for e in conn.execute("SELECT * FROM entities WHERE entity_type=?", (kind,))
                               if normalize(e["display_name"]) == normalize(name) and safe_url(e["canonical_url"]) == url]
                    if len(matches) > 1:
                        receipt["conflicts"].append({"recordId": rid, "reason": "Multiple matching identities; manual resolution required."})
                        continue
                    if matches:
                        old, eid = matches[0], matches[0]["id"]
                if old:
                    receipt["reused"].append({"recordId": rid, "entityId": eid})
                    if rid == "person_dair_ai":
                        conn.execute("UPDATE entities SET entity_type='organization' WHERE id=?", (eid,))
                else:
                    conn.execute("INSERT INTO entities(id,entity_type,display_name,canonical_url,status,raw_json,created_at,updated_at) VALUES(?,?,?,?,'candidate',?,?,?)",
                                 (eid, kind, name, url, json.dumps({"directory_record": rid}), receipt["at"], receipt["at"]))
                    receipt["added"].append({"recordId": rid, "entityId": eid})
                conn.execute("INSERT INTO wb_directory_records VALUES(?,?,?,?) ON CONFLICT(record_id) DO UPDATE SET payload_json=excluded.payload_json,imported_at=excluded.imported_at",
                             (rid, eid, json.dumps(record, ensure_ascii=False), receipt["at"]))
                missing = [c for c in CHANNELS if not (url if c == "website" else channels.get(c))]
                if missing:
                    receipt["missing"].append({"recordId": rid, "channels": missing})
        receipt["receiptPath"] = str(folder / "receipt.json")
        Path(receipt["receiptPath"]).write_text(json.dumps(receipt, ensure_ascii=False, indent=2))
    return receipt


def projections(store):
    with store.connection() as conn:
        entities = [dict(r) for r in conn.execute("SELECT * FROM entities ORDER BY display_name,id")]
        records = [dict(r) for r in conn.execute("SELECT * FROM wb_directory_records ORDER BY rowid")]
        events = [dict(r) for r in conn.execute("SELECT id,url,entities_json,captured_at FROM wb_items ORDER BY captured_at DESC,id")]
    readable_urls = {}
    # A matching local entry is useful only when its current body is readable.
    by_url = {safe_url(e["url"]): e["id"] for e in events}
    grouped = {}
    for row in records:
        grouped.setdefault(row["entity_id"], []).append(json.loads(row["payload_json"]))
    targets, concepts, works = [], {}, {}
    for entity in entities:
        eid, metadata = entity["id"], grouped.get(entity["id"], [])
        topics, channels, recommendations = {}, {}, []
        for record in metadata:
            for label in record.get("topics", []):
                label = " ".join(label.split())
                if not label:
                    continue
                cid = key("concept_", normalize(label))
                topic = concepts.setdefault(cid, {"id": cid, "name": label, "kind": "concept", "basis": "directory_topic", "targetIds": [], "labels": []})
                if label not in topic["labels"]:
                    topic["labels"].append(label)
                if eid not in topic["targetIds"]:
                    topic["targetIds"].append(eid)
                topics[cid] = {"id": cid, "name": topic["name"], "basis": "directory_topic"}
            for channel, url in {"website": record.get("identity_url"), **record.get("channels", {})}.items():
                url = safe_url(url)
                if url:
                    channels[(channel, url)] = {"type": channel, "url": url, "status": "unverified", "lastSuccess": None}
            artifact = record.get("artifact")
            recommended = ([artifact] if isinstance(artifact, dict) else []) + [
                {"title": url, "url": url, "type": "further reading"} for url in record.get("more", []) if isinstance(url, str)]
            for work in recommended:
                url = safe_url(work.get("url"))
                if not url:
                    continue
                wid = key("work_", url)
                item = works.setdefault(wid, {"id": wid, "name": work.get("title") or url, "url": url,
                                             "kind": "work", "workType": work.get("type", "reading"),
                                             "relation": "recommended_reading", "eventId": None,
                                             "targetIds": [], "conceptIds": [], "reviews": []})
                if eid not in item["targetIds"]:
                    item["targetIds"].append(eid)
                if work.get("review"):
                    review = {"text": work["review"], "recordId": record["id"], "checkedOn": record.get("checked_on")}
                    if review not in item["reviews"]:
                        item["reviews"].append(review)
                recommendations.append(wid)
        for wid in recommendations:
            works[wid]["conceptIds"] = sorted(set(works[wid]["conceptIds"]) | set(topics))
        related_events = [e for e in events if any(t["id"] == eid for t in json.loads(e["entities_json"]))]
        targets.append({
            "id": eid, "name": entity["display_name"], "kind": entity["entity_type"],
            "canonicalUrl": safe_url(entity["canonical_url"]), "concepts": list(topics.values()),
            "channels": list(channels.values()), "workIds": list(dict.fromkeys(recommendations)),
            "whyTracked": next((r["why"] for r in metadata if r.get("why")), None),
            "directory": {"records": metadata, "reviewStatus": "deep_reviewed" if any(r.get("status") == "deep_reviewed" for r in metadata) else (metadata[0].get("status", "candidate") if metadata else "not_catalogued"),
                          "checkedOn": max((r["checked_on"] for r in metadata if r.get("checked_on")), default=None),
                          "autoCapture": "unverified", "missingChannels": [c for c in CHANNELS if c not in {v["type"] for v in channels.values()}],
                          "questions": [r["open_questions"] for r in metadata if r.get("open_questions")],
                          "classificationNotes": [r["classificationNote"] for r in metadata if r.get("classificationNote")]},
            "activityCount": len(related_events), "lastCapturedAt": related_events[0]["captured_at"] if related_events else None,
        })
    for item in works.values():
        event_id = by_url.get(item["url"])
        if event_id:
            if event_id not in readable_urls:
                readable_urls[event_id] = store.reader(event_id)["bodyStatus"] == "available"
            if readable_urls[event_id]:
                item["eventId"] = event_id
        item["targetCount"] = len(item["targetIds"])
    for item in concepts.values():
        item["targetCount"] = len(item["targetIds"])
        item["workCount"] = sum(item["id"] in w["conceptIds"] for w in works.values())
    return targets, list(concepts.values()), list(works.values())


def query(store, *, category="all", q="", kind="", concept="", entity_id="", limit=100, offset=0):
    targets, concepts, works = projections(store)
    items = concepts if category == "concepts" else works if category == "works" else targets
    if category == "people":
        items = [t for t in items if t["kind"] == "person"]
    elif category == "labs":
        items = [t for t in items if t["kind"] in LAB_KINDS]
    if kind:
        items = [t for t in items if t["kind"] == kind]
    if entity_id:
        items = [t for t in items if entity_id in t.get("targetIds", [])]
    if concept:
        items = [t for t in items if concept in t.get("conceptIds", [c["id"] for c in t.get("concepts", [])])]
    if q:
        needle = normalize(q)
        items = [t for t in items if needle in normalize(" ".join([t["name"], t.get("whyTracked") or "", *[c["name"] for c in t.get("concepts", [])]]))]
    items = sorted(items, key=lambda t: (normalize(t["name"]), t["id"]))
    return {"items": items[offset:offset + limit], "total": len(items),
            "nextOffset": offset + limit if offset + limit < len(items) else None,
            "kinds": sorted({t["kind"] for t in targets}),
            "concepts": sorted(concepts, key=lambda c: normalize(c["name"]))}


def extend_profile(store, profile):
    targets, _, works = projections(store)
    target = next((t for t in targets if t["id"] == profile["identity"]["id"]), None)
    if not target:
        return {**profile, "concepts": [], "works": [], "directory": None}
    profile["identity"]["canonicalUrl"] = safe_url(profile["identity"]["canonicalUrl"])
    profile["concepts"] = target["concepts"]
    profile["works"] = [w for w in works if w["id"] in target["workIds"]]
    profile["directory"] = target["directory"]
    profile["whyTracked"] = profile["whyTracked"] or target["whyTracked"]
    profile["channels"] = [c for c in profile["channels"] if safe_url(c["url"])]
    for channel in target["channels"]:
        if not any(c["url"] == channel["url"] for c in profile["channels"]):
            profile["channels"].append(channel)
    profile["gaps"] = []
    if not profile["identity"]["canonicalUrl"]:
        profile["gaps"].append("Official identity page has not been confirmed.")
    if not profile["topics"] and not target["concepts"]:
        profile["gaps"].append("Research directions have not been catalogued.")
    if not profile["channels"]:
        profile["gaps"].append("No public channels have been recorded yet.")
    if not profile["activity"]:
        profile["gaps"].append("No local activity is linked to this target. Directory import does not fetch news.")
    return profile
