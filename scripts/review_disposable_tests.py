"""Refresh the existing T1-T6 proof packet; no execute/delete option exists."""
from __future__ import annotations

import argparse
from datetime import UTC, datetime
import hashlib
import json
import os
from pathlib import Path
import sys

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
from getinfo.runtime.disposable_review import review_file, validate_replays

ROOTS = dict(zip((f"T{i}" for i in range(1, 7)), (
    "output/application-foundation-final-pytest", "output/pytest-research-regression-oct08",
    "output/pytest-cpa-checkpoint-oct08", "output/pytest-cpa-sse-final-oct08",
    "output/pytest-cpa-sse-green-oct08", "output/pytest-research-reads-oct08")))


def prepare(packet: Path, output: Path, sdk_proof: Path):
    output.mkdir(parents=True, exist_ok=False, mode=0o700)
    read = lambda name: json.loads((packet / name).read_text())
    backend = read("replay-backend-receipt.json")
    sdk = json.loads((sdk_proof / "replay-sdk-receipt.json").read_text())
    if backend["exit_code"] or sdk["exit_code"] or backend["network_models_used"] or sdk["provider_calls"]:
        raise ValueError("Successful deterministic regeneration receipts required")
    metadata = read("groups-metadata.json")
    verification = validate_replays(backend, sdk, packet / "replay-backend.xml", sdk_proof / "replay-sdk.xml",
                                  metadata["test_scopes"], allow_incomplete=True)
    unverified = set(verification["unverifiedScopes"])
    scopes = {group: {s["scope"] for s in metadata["test_scopes"] if s["group"] == group} for group in ROOTS}
    generated = set(backend["test_scopes"]) | set(sdk["test_scopes"])
    if any(required - generated for required in scopes.values()):
        raise ValueError("Regeneration scope coverage incomplete")
    # Preserve negative DB literals in place as well as the prior small recovery copy.
    retained = {v["path"] for v in json.loads((packet / "regression-preservation/negative-database-fixtures.json").read_text())}
    failures, actions = [], []
    for item in read("cleanup-manifest.json")["items"]:
        if item["path"] in retained:
            continue
        group = item["group"]
        try:
            if (group, Path(item["path"]).parts[2]) in unverified:
                raise ValueError("No exact passing test node covers this historical scope; preserve")
            action = review_file(REPO, item, allowed_root=ROOTS[group], regenerated_scopes=scopes[group])
            action.update(group=group, originalRetentionClass=item["retention_class"],
                          proposedPolicy="disposable_test_state.v0.1",
                          actionId=hashlib.sha256((item["path"] + "\0" + item["sha256"]).encode()).hexdigest()[:24])
            actions.append(action)
        except (OSError, ValueError) as exc:
            failures.append({"path": item["path"], "reason": str(exc)})
    evidence_paths = ["cleanup-manifest.json", "replay-backend-receipt.json", "replay-backend.xml",
                      "test-databases.json", "groups-metadata.json",
                      "regression-preservation/negative-database-fixtures.json"]
    batch = {"schema": "disposable-test-review.v0.1", "createdAt": datetime.now(UTC).isoformat(),
             "sourceCommit": backend["base_sha"], "approvalRequired": True, "executionAuthorized": False,
             "policyStatus": "proposed_not_approved", "actions": actions, "blocked": failures,
             "unverifiedScopes": sorted(unverified),
             "preservedNegativeDatabases": sorted(retained),
             "proofs": {name: hashlib.sha256((packet / name).read_bytes()).hexdigest() for name in evidence_paths},
             "sdkProofs": {name: hashlib.sha256((sdk_proof / name).read_bytes()).hexdigest()
                           for name in ("replay-sdk-receipt.json", "replay-sdk.xml")}}
    encoded = json.dumps(batch, sort_keys=True, separators=(",", ":")).encode()
    batch["batchSha256"] = hashlib.sha256(encoded).hexdigest()
    (output / "batch.json").write_text(json.dumps(batch, indent=2) + "\n")
    summary = {"batchSha256": batch["batchSha256"], "executionAuthorized": False,
               "actualReclaimedBytes": 0, "blockedFiles": len(failures),
               "groups": {g: {"files": sum(a["group"] == g for a in actions),
                                "allocatedBytes": sum(a["allocatedBytes"] for a in actions if a["group"] == g)} for g in ROOTS}}
    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    lines = ["# Exact Disposable Test Approval Batch", "", f"Batch SHA: `{batch['batchSha256']}`", "",
             "PROPOSED POLICY ONLY. No authorization and no deletion. Exact files are in batch.json.", "",
             "| Action | Root (individual files only) | Files | Allocated bytes |", "| --- | --- | ---: | ---: |"]
    for g, value in summary["groups"].items():
        lines.append(f"| LC-{g} | `{ROOTS[g]}` | {value['files']} | {value['allocatedBytes']} |")
    lines += ["", "Each action depends on the successful fixed-ref replay receipts, unchanged content/metadata,",
              "no live consumers/writers, and explicit approval of BOTH the proposed policy and this exact batch.",
              "Before future execution: refresh every hash/inode, stop writers, bind user approval to the final batch",
              "and a <=2h execution window. No parent-directory removal, wildcard, links or inherited approvals.",
              "Unique runtime/private evidence/backups remain outside this exception and need independent restore proof.",
              "APFS shared blocks may make actual volume-space change smaller; allocation is not a promise of physical freeing."]
    (output / "approval.md").write_text("\n".join(lines) + "\n")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--packet", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--sdk-proof", type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    print(json.dumps(prepare(args.packet, args.output, args.sdk_proof), indent=2))
