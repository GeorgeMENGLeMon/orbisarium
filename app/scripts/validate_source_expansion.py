#!/usr/bin/env python3
"""Offline integrity/acceptance audit of one isolated collector export."""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"src"))

from getinfo.sources.identity import canonicalize_url


def validate(root: Path, transport: Path) -> dict:
    root, transport = root.resolve(), transport.resolve()
    data = json.loads((root/"manifest.json").read_text())["data"]
    receipt = json.loads((transport/"receipt.json").read_text())
    errors, checked = [], {}
    for row in receipt["requests"].values():
        if row["status"] != "received":
            continue
        path = (transport/row["payload_path"]).resolve()
        if not path.is_relative_to(transport/"responses") or hashlib.sha256(path.read_bytes()).hexdigest() != row["sha256"]:
            errors.append("Transport response hash/path mismatch")
        checked[row["sha256"]] = row
    versions = {row["id"]: row for row in data["document_versions"]}
    for version in versions.values():
        path = (root/"archive/objects"/version["object_path"]).resolve()
        if not path.is_relative_to(root/"archive/objects") or hashlib.sha256(path.read_bytes()).hexdigest() != version["content_sha256"]:
            errors.append("Original DocumentVersion hash/path mismatch: "+version["id"])
        if version["content_sha256"] not in checked or version["raw"].get("datasetClass") != data["dataset_class"]:
            errors.append("Missing transport receipt or mismatched dataset: "+version["id"])
    source_records = {row["recordId"]: row for row in data["provenance_records"]}
    for record in source_records.values():
        digest = hashlib.sha256(json.dumps(record["fields"], sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        if digest != record["sha256"]:
            errors.append("Source-record hash mismatch: "+record["recordId"])
    for event in data["events"]:
        for ref in event["source_versions"]:
            version = versions.get(ref["version_id"])
            if not version or version["document_id"] != ref["document_id"] or version["content_sha256"] != ref["content_sha256"]:
                errors.append("Dangling or mismatched event source reference: "+event["id"])
            locator = source_records.get("collector_projection:"+ref["observation_id"], {}).get("fields", {}).get("record_locator")
            if locator != ref["record_locator"]:
                errors.append("Event locator does not resolve to saved observation: "+event["id"])
    for profile in data["person_source_discovery"]:
        ref = profile.get("source_version_ref")
        if not ref:
            continue
        version = versions.get(ref["version_id"])
        if not version or version["content_sha256"] != profile["homepage_payload_sha256"]:
            errors.append("Homepage identity evidence does not resolve: "+profile["display_name"])
        if profile["current_employment_confirmed"] or profile["affiliation_assertions"]:
            errors.append("Collector inferred employment: "+profile["display_name"])
    for proposal in data["candidate_signals"]:
        view = proposal["view"]
        version = versions.get(view["documentVersionId"])
        if not version or canonicalize_url(version["source_url"]) != canonicalize_url(view["sourceUrl"]):
            errors.append("Candidate Signal source does not resolve")
        if view["state"] != "candidate" or proposal["review_state"] != "pending_approval" or proposal["canonicalMutation"]:
            errors.append("Unapproved candidate mutation")
        for refs in view["provenance"].values():
            for ref in refs:
                if ref["record"] not in source_records:
                    errors.append("Dangling candidate provenance reference")
        if view["recordedAt"]["value"] < view["observedAt"]["value"]:
            errors.append("Recorded time predates the public observation")
    cutoff = data["source_coverage"]["as_of"]
    if any(row["captured_at"] > cutoff for row in data["successful_captures"]):
        errors.append("Coverage cutoff predates its source captures")
    database = root/"archive/data/slice.sqlite"
    with sqlite3.connect(database.as_uri()+"?mode=ro", uri=True) as conn:
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        canonical_writes = conn.execute("SELECT count(*) FROM dossier_events WHERE event_type IN ('read_slice.assertion','read_slice.signal','read_slice.change_review')").fetchone()[0]
    if integrity != "ok" or canonical_writes:
        errors.append("Archive integrity or canonical mutation check failed")
    protected = json.loads((root/"protected-state.json").read_text())
    if not protected["protected_unchanged"]:
        errors.append("Protected state changed")
    multiple = [row for row in data["events"] if row["deduplicated_source_count"] > 1
                and any(key.startswith("release:") for key in row["resolution_keys"])]
    current_papers = [row for row in data["paper_identity_links"] if row["identity_state"] == "supported"
                      and row.get("published_at") and data["scope"]["start"] <= row["published_at"][:10] <= data["scope"]["end"]]
    acceptance = {
        "multi_source_official_release": "PASS" if multiple else "GAP",
        "multiple_homepage_linked_profiles": "PASS" if any(len(p["profiles"]) >= 2 for p in data["person_source_discovery"]) else "GAP",
        "recent_paper_exact_person_identity": "PASS" if current_papers else "GAP",
        "blocked_source_not_inactivity": "PASS" if data["failed_captures"] and all(r["activity_state"] == "unknown_access_blocked" for r in data["failed_captures"]) else "GAP",
        "observation_pending_signal_without_canonical_write": "PASS" if data["candidate_signals"] and canonical_writes == 0 else "GAP",
    }
    return {"integrity_status": "FAIL" if errors else "PASS", "errors": errors,
            "acceptance_status": "PARTIAL" if "GAP" in acceptance.values() else "PASS", "acceptance": acceptance,
            "received_transport_responses_checked": sum(r["status"] == "received" for r in receipt["requests"].values()),
            "unique_payload_hashes_checked": len(checked), "original_versions_checked": len(versions),
            "provenance_records_checked": len(source_records), "sqlite_integrity": integrity,
            "canonical_mutations": canonical_writes, "protected_unchanged": protected["protected_unchanged"],
            "network_calls_by_validator": 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--transport", type=Path, required=True)
    parser.add_argument("--receipt", type=Path, required=True)
    args = parser.parse_args()
    result = validate(args.root, args.transport)
    args.receipt.write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True)+"\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if result["integrity_status"] != "PASS":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
