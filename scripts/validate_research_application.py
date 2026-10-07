#!/usr/bin/env python3
"""Capture real adapter DTOs for strict frozen-contract TypeScript validation."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path

from fastapi.testclient import TestClient

from getinfo.api.app import create_app
from getinfo.application.research import ResearchApplication


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    args = parser.parse_args()
    root = args.output_root
    if root.exists():
        raise SystemExit("Use a fresh output root; no receipts or stores are overwritten.")
    packet = json.loads(args.bundle.read_text())
    for dataset in ("grounded", "synthetic"):
        app = ResearchApplication.prepare_export(root / dataset, packet, dataset)
        app.close()
    factories = {d: (lambda dataset=d: ResearchApplication.connect(root / dataset, dataset))
                 for d in ("grounded", "synthetic")}
    paths = {
        "snapshot": ("EntitySnapshot", "grounded/entities/fixture_work_arxiv_2210_03629/snapshot"),
        "search": ("SearchResponse", "grounded/search?query=ReAct"),
        "neighborhood": ("LocalNeighborhood", "grounded/entities/fixture_work_arxiv_2210_03629/neighborhood"),
        "question": ("ResearchQuestionView", "synthetic/questions/fixture_question_a"),
        "thread": ("ResearchThreadView", "synthetic/threads/fixture_thread_a"),
        "evidence": ("EvidenceReference", "grounded/evidence/fixture_evidence_react_method")}
    values = {}
    dbs = [root / d / "data/slice.sqlite" for d in ("grounded", "synthetic")]
    before = [hashlib.sha256(p.read_bytes()).hexdigest() for p in dbs]
    with TestClient(create_app(research_services=factories)) as client:
        for name, (_, path) in paths.items():
            response = client.get("/api/v1/research/" + path)
            if response.status_code != 200:
                raise RuntimeError(f"read adapter failed: {path} {response.status_code}")
            values[name] = response.json()
        signals = client.get("/api/v1/research/grounded/signals?entity_id=org_anthropic").json()
        values["signal"] = signals[0]
        paths["signal"] = ("SignalView", "grounded/signals")
    unchanged = before == [hashlib.sha256(p.read_bytes()).hexdigest() for p in dbs]
    if not unchanged:
        raise RuntimeError("HTTP read changed the prepared database")
    contract = Path(__file__).resolve().parents[1] / "docs/contracts/ui-read-model-v0.1.ts"
    import_path = Path(os.path.relpath(contract.with_suffix(""), root)).as_posix()
    if not import_path.startswith("."):
        import_path = "./" + import_path
    text = "import type { " + ", ".join(sorted({p[0] for p in paths.values()})) + " } from " + json.dumps(import_path) + ";\n"
    for name, value in values.items():
        text += "const " + name + " = " + json.dumps(value, ensure_ascii=False) + " satisfies " + paths[name][0] + ";\n"
    (root / "actual-read-models.json").write_text(json.dumps(values, indent=2, sort_keys=True, ensure_ascii=False) + "\n")
    (root / "read-typecheck.ts").write_text(text)
    receipt = {"status": "passed", "adapter": "FastAPI ASGI TestClient, not live collection",
               "databaseUnchanged": unchanged, "views": list(values),
               "typecheck": "run strict tsc on read-typecheck.ts separately", "fixtureMode": True}
    (root / "validation.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print(json.dumps(receipt, indent=2))


if __name__ == "__main__":
    main()
