#!/usr/bin/env python3
"""Opt-in deterministic SDK demonstration; no credentials or provider requests."""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
from pathlib import Path

from getinfo.ai_tools.research import ResearchTools
from getinfo.ai_tools.sdk_agent import deterministic_react_model, run_research_agent
from getinfo.application.research import ResearchApplication


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    args = parser.parse_args()
    if args.output_root.exists():
        raise SystemExit("Use a fresh output directory; existing runs are not deleted or overwritten.")
    packet = json.loads(args.bundle.read_text())
    root = args.output_root
    root.mkdir(parents=True)
    app = ResearchApplication.prepare_export(root / "grounded", packet, "grounded", clock=lambda: packet["projectionAsOf"])
    try:
        before = app.canonical_state()
        model = deterministic_react_model()
        result = asyncio.run(run_research_agent(ResearchTools(app), model=model, provider="offline",
                                               model_name="scripted-model", run_id="react-offline"))
        model.assert_complete()
        unchanged = app.canonical_state() == before
        if not unchanged:
            raise RuntimeError("proposal-first run changed canonical domain state")
        evidence = result["answer"]["evidenceIds"][0]
        graph = app.get_local_neighborhood("fixture_work_arxiv_2210_03629")
        views = {"snapshot": app.get_entity_snapshot(graph["center"]["id"]),
                 "search": app.search_library("ReAct"), "neighborhood": graph,
                 "signal": app.get_signals("org_anthropic")[0],
                 "evidence": app.get_evidence(evidence),
                 "relations": [app.get_relation(r) for r in graph["relationIds"]],
                 "assertions": [app.get_assertion(c["assertion"]["id"], c["assertion"]["revision"])
                                for n in graph["nodes"] for c in n["relationContext"]],
                 "existingQuestions": app.list_research_questions(graph["center"]["id"]),
                 "proposals": app.list_proposals()}
        report = {"mode": "OFFLINE_SDK_TEST_NOT_LIVE_AI", "canonicalStateUnchanged": unchanged,
                  "bundleSha256": hashlib.sha256(args.bundle.read_bytes()).hexdigest(),
                  "modelCalls": len(model.calls), "toolCalls": len(result["audit"]["toolCalls"]),
                  "noProviderRequests": True, "noMonitoringEnabled": True}
        for filename, value in (("agent-trace.json", result), ("read-models.json", views), ("validation.json", report)):
            (root / filename).write_text(json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n")
        print(json.dumps(report, indent=2))
    finally:
        app.close()


if __name__ == "__main__":
    main()
