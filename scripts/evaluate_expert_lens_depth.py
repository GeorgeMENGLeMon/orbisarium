#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from getinfo.intelligence.expert_corpus import build_expert_corpus_seed, build_source_chunks_from_expert_corpus
from getinfo.intelligence.expert_lens import load_expert_lens_profiles
from getinfo.intelligence.expert_lens_depth_loop import evaluate_expert_lens_depth, write_depth_loop_evaluation
from getinfo.intelligence.expert_lens_rag import build_expert_lens_rag_workflow
from getinfo.utils import new_run_id


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _current_scaffold_state() -> dict[str, Any]:
    profiles = load_expert_lens_profiles("config/expert-lens-profiles.yaml")
    expert_seed = build_expert_corpus_seed(profiles=profiles)
    signal_context = {
        "title": "Expert Lens RAG + Debate harness current scaffold audit",
        "summary": (
            "Audit the current local Expert Lens implementation. The system has profile config, "
            "RAG workflow builders, strict non-attribution prompts, and deterministic tests, but "
            "does not yet have a populated expert corpus, live high-reasoning debate runs, or "
            "closed multi-iteration exploration history."
        ),
        "topics": ["expert lenses", "RAG", "multi-agent debate", "research invention"],
        "source_url": "file://docs/architecture/expert-lens-rag-debate-harness.md",
    }
    workflow = build_expert_lens_rag_workflow(
        signal_context=signal_context,
        profiles=profiles,
        expert_documents=expert_seed["expert_corpus_documents"],
        min_lenses=3,
        max_lenses=6,
    )
    source_document_chunks = [
        {
            "chunk_id": "local_architecture_doc_chunk_0",
            "document_id": "docs/architecture/expert-lens-rag-debate-harness.md",
            "source_url": "file://docs/architecture/expert-lens-rag-debate-harness.md",
            "title": "Expert Lens RAG + Debate Harness architecture",
            "text": signal_context["summary"],
        }
    ]
    source_document_chunks.extend(
        build_source_chunks_from_expert_corpus(expert_seed["expert_corpus_documents"], max_chunks=40)
    )
    return {
        "workflow": workflow,
        "neutral_output": {},
        "lens_outputs": [],
        "debate_output": {},
        "analysis_artifact": {},
        "expert_corpus_documents": expert_seed["expert_corpus_documents"],
        "source_document_chunks": source_document_chunks,
        "idea_signatures": expert_seed["expert_idea_signatures"],
        "loop_history": [],
        "execution_trace": [],
    }


def _state_from_file(path: Path) -> dict[str, Any]:
    state = _read_json(path)
    if "workflow" not in state:
        raise SystemExit(f"{path} must contain a top-level workflow object")
    return state


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate Expert Lens RAG + Debate depth against the strict 9.5 rubric.")
    parser.add_argument("--state-json", type=Path, help="Optional state JSON from a real run.")
    parser.add_argument(
        "--artifact-dir",
        type=Path,
        default=Path("artifacts/evaluations"),
        help="Directory where evaluation artifacts should be written.",
    )
    parser.add_argument("--iteration-id", default=None, help="Stable iteration id. Defaults to a generated run id.")
    args = parser.parse_args()

    state = _state_from_file(args.state_json) if args.state_json else _current_scaffold_state()
    evaluation = evaluate_expert_lens_depth(
        workflow=state.get("workflow") or {},
        neutral_output=state.get("neutral_output") or {},
        lens_outputs=state.get("lens_outputs") or [],
        debate_output=state.get("debate_output") or {},
        analysis_artifact=state.get("analysis_artifact") or {},
        expert_corpus_documents=state.get("expert_corpus_documents") or [],
        source_document_chunks=state.get("source_document_chunks") or [],
        idea_signatures=state.get("idea_signatures") or [],
        loop_history=state.get("loop_history") or [],
        execution_trace=state.get("execution_trace") or [],
    )
    iteration_id = args.iteration_id or new_run_id("expert_lens_depth")
    output_path = write_depth_loop_evaluation(args.artifact_dir, evaluation, iteration_id=iteration_id)
    print(json.dumps({"status": evaluation["status"], "overall_score": evaluation["overall_score"], "path": str(output_path)}, ensure_ascii=False))
    return 0 if evaluation["status"] == "pass" else 2


if __name__ == "__main__":
    raise SystemExit(main())
