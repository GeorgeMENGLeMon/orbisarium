#!/usr/bin/env python3
"""Run one offline backend acceptance case in a new, isolated directory."""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from getinfo.research_slice.demo import run_demo, validate_traceability

DTO_TYPES = {
    "EntitySnapshot": "EntitySnapshot",
    "AssertionView": "AssertionView[]",
    "TemporalFactView": "TemporalFactView[]",
    "EntityRelationView": "EntityRelationView[]",
    "SignalView": "SignalView[]",
    "ResearchQuestionView": "ResearchQuestionView[]",
    "ResearchThreadView": "ResearchThreadView[]",
    "CandidateAnswerView": "CandidateAnswerView[]",
    "EvidenceReference": "EvidenceReference[]",
    "QuestionRevision": "QuestionRevision[]",
    "SearchResponse": "SearchResponse",
    "LocalNeighborhood": "LocalNeighborhood",
    "HistoryNeighborhood": "LocalNeighborhood",
    "TrackedEntity": "TrackedEntity[]",
}


def write_outputs(result, root):
    contract = os.path.relpath(REPO / "docs/contracts/ui-read-model-v0.1", root).replace(os.sep, "/")
    if not contract.startswith("."):
        contract = "./" + contract
    types = sorted({t.removesuffix("[]") for t in DTO_TYPES.values()})
    lines = [f'import type {{ {", ".join(types)} }} from {json.dumps(contract)};']
    checks = {}
    for dataset in ("grounded", "demo"):
        models = result[dataset]
        checks[dataset] = validate_traceability(models)
        (root / f"{dataset}-read-models.json").write_text(json.dumps(models, ensure_ascii=False, indent=2) + "\n")
        for name, type_ in DTO_TYPES.items():
            literal = json.dumps(models[name], ensure_ascii=False)
            lines.append(f"export const {dataset}_{name} = {literal} satisfies {type_};")
    (root / "read-models.typecheck.ts").write_text("\n".join(lines) + "\n")
    (root / "before-snapshot.demo.json").write_text(json.dumps(result["beforeSnapshot"], ensure_ascii=False, indent=2) + "\n")
    receipt = {
        "purpose": "One deterministic backend slice; not production monitoring or new research collection",
        "networkCalls": 0, "modelCalls": 0, "productionDatabaseTouched": False,
        "newMigrations": 0, "frontendChanged": False,
        "groundedSourceBasis": "Existing frozen, source-checked input; capture dates are not refreshed",
        "demonstration": "Fictional scenario only, stored separately from grounded data",
        "validatedSourcePointers": checks,
        "outputs": {"grounded": "grounded-read-models.json", "synthetic": "demo-read-models.json", "types": "read-models.typecheck.ts"},
        "monitoringCounts": {k: len(v) for k, v in result["demo"]["MonitoringFlow"].items()},
        "searchCounts": {k: v["total"] for k, v in result["grounded"]["SearchResponse"]["groups"].items()},
        "beforeCurrentFacts": result["beforeSnapshot"]["currentFactRefs"],
        "afterCurrentFacts": result["demo"]["EntitySnapshot"]["currentFactRefs"],
        "limitations": ["Human-declared source-bound review, no autonomous verifier", "30-day freshness policy is prototype-only",
                        "Journal scans are bounded local adapters, not production indexes", "No new API or UI integration"],
    }
    (root / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    now = datetime.now(timezone.utc)
    parser.add_argument("--run-root", type=Path, default=REPO / "artifacts/runs" / now.date().isoformat() / ("research-read-slice-" + uuid4().hex[:8]))
    args = parser.parse_args()
    root = args.run_root.expanduser().resolve()
    if root.exists() and any(root.iterdir()):
        parser.error("run root must be new or empty; existing databases/artifacts are never overwritten")
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    result = run_demo(root, REPO / "docs/context/ui-grounded-fixtures/model-v0.1")
    receipt = write_outputs(result, root)
    print(json.dumps({"runRoot": str(root), **receipt}, indent=2))


if __name__ == "__main__":
    main()
