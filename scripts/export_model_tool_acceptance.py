#!/usr/bin/env python3
"""Deterministically export saved, sanitized live receipts; no provider requests."""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def compact_call(call):
    result = call.get("result")
    summary = None
    if isinstance(result, dict):
        summary = {key: result[key] for key in
                   ("id", "ref", "displayName", "state", "status", "epistemicCategory") if key in result}
        if "groups" in result:
            summary["groups"] = {key: {"total": group["total"], "labels": [i["label"] for i in group["items"]]}
                                 for key, group in result["groups"].items()}
        if "evidence" in result:
            summary["evidenceIds"] = [item["id"] for item in result["evidence"]]
        if "scope" in result:
            summary["scope"] = result["scope"]
    elif isinstance(result, list):
        summary = {"count": len(result)}
    return {"name": call["name"], "status": call["status"], "inputs": call["inputs"],
            "outputSummary": summary, "error": call.get("error"), "latencyMs": call["latencyMs"]}


def export(attempts, supplemental, approval):
    runs = []
    capabilities = []
    resources = {"entities": {}, "evidence": {}}
    for index, receipt in enumerate(attempts, start=1):
        for role in ("configured", "reference"):
            if role not in receipt:
                continue
            result = receipt[role]
            workflow = result.get("workflow", {})
            audit = workflow.get("audit") or {}
            for call in audit.get("toolCalls", []):
                value = call.get("result")
                if not isinstance(value, dict):
                    continue
                snapshot = value.get("snapshot", value)
                if "displayName" in snapshot and "ref" in snapshot:
                    resources["entities"][snapshot["ref"]["id"]] = {
                        key: snapshot[key] for key in ("ref", "displayName", "canonicalUrl", "origin", "provenance")
                        if key in snapshot}
                for evidence in value.get("evidence", []):
                    resources["evidence"][evidence["id"]] = evidence
            usage = result.get("usage", [])
            runs.append({"id": f"attempt-{index}-{role}", "modelRole": role,
                "datasetClass": "grounded", "status": result["status"], "metadata": result["metadata"],
                "request": result["userRequest"], "additionalRequest": result["additionalProposalRequest"],
                "toolCalls": [compact_call(call) for call in audit.get("toolCalls", [])],
                "objectRefs": audit.get("objectRefsAccessed", []), "evidenceIds": audit.get("evidenceRefsAccessed", []),
                "sourceRefs": audit.get("sourceRefsAccessed", []), "finalAnswer": workflow.get("answer"),
                "failure": workflow.get("error") or result["capabilities"].get("failure"),
                "proposals": result.get("proposals", []), "approval": result.get("approvalTest"),
                "failureTest": {key: value for key, value in result.get("failureTest", {}).items() if key != "audit"},
                "canonicalStateUnchanged": result.get("canonicalStateUnchanged", receipt["protectedFilesUnchanged"]),
                "usage": {"requests": result["requests"], "requestsWithUsage": len(usage),
                          **{name: sum(u[name] for u in usage) for name in ("inputTokens", "outputTokens", "totalTokens")},
                          "costUsd": None, "basis": "Only usage present in gateway responses; not billing or all failed work"}})
            capabilities.append({"attempt": index, "role": role, **result["capabilities"]})
    audit = supplemental.get("audit") or {}
    fixture = {"schemaVersion": "agent-run-design.v0.1", "purpose": "Saved real-model acceptance cases; not a frozen UI/domain contract",
        "observationsNotResearchTruth": True, "hiddenReasoningIncluded": False,
        "runs": runs, "resources": resources, "supplementalProposalProbe": {
            "datasetClass": "grounded", "notMainWorkflowAcceptance": True,
            "metadata": supplemental["metadata"], "request": supplemental["userRequest"],
            "toolCalls": [compact_call(call) for call in audit.get("toolCalls", [])],
            "objectRefs": audit.get("objectRefsAccessed", []), "evidenceIds": audit.get("evidenceRefsAccessed", []),
            "sourceRefs": audit.get("sourceRefsAccessed", []), "finalAnswer": supplemental.get("finalAnswer"),
            "proposals": supplemental.get("proposals", []), "verdict": supplemental["proposalFirst"],
            "error": supplemental.get("error")},
        "approvalProbe": {"datasetClass": approval.get("approvalDataset"),
            "proposalOrigin": approval.get("approvalProposalOrigin"), **approval.get("approvalTest", {})},
        "notes": ["A failed configured model is not replaced by a passing reference model.",
                  "A protocol PASS is not an autonomous research-workflow PASS.",
                  "Model interpretations and proposals are unverified, even when based on grounded Library records.",
                  "Approval-only fictional cases, if present, are explicitly separate from grounded research.",
                  "Summary output is deliberate; complete public tool outputs remain in run receipts."]}
    return fixture, {"schemaVersion": "model-runtime-capabilities.v0.1", "results": capabilities}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--attempt", action="append", type=Path, required=True)
    parser.add_argument("--supplemental", type=Path, required=True)
    parser.add_argument("--approval", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    fixture, capabilities = export([json.loads(path.read_text()) for path in args.attempt],
                                   json.loads(args.supplemental.read_text()), json.loads(args.approval.read_text()))
    args.output.mkdir(parents=True, exist_ok=True)
    for filename, value in (("agent-run-fixture.json", fixture), ("model-runtime-capabilities.json", capabilities)):
        (args.output / filename).write_text(json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n")
    print(json.dumps({"files": [str(args.output / name) for name in
                               ("agent-run-fixture.json", "model-runtime-capabilities.json")],
                      "networkRequests": 0, "runs": len(fixture["runs"])}))


if __name__ == "__main__":
    main()
