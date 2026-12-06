#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path

from getinfo.intelligence.expert_corpus import (
    build_expert_corpus_seed,
    build_source_chunks_from_expert_corpus,
    collect_expert_corpus_documents,
    expand_expert_corpus_with_openalex_papers,
)
from getinfo.intelligence.expert_lens import load_expert_lens_profiles
from getinfo.intelligence.expert_lens_depth_runner import run_expert_lens_depth_iteration
from getinfo.intelligence.expert_lens_depth_runner import run_expert_lens_depth_loop
from getinfo.utils import new_run_id


def _default_signal_context() -> dict:
    return {
        "title": "Expert Lens RAG + Debate live iteration smoke signal",
        "summary": (
            "Run one executable Expert Lens depth iteration to verify neutral baseline, "
            "lens-specific invention workers, cross-lens debate, analysis artifact compilation, "
            "and strict 9.5 depth evaluation."
        ),
        "topics": ["expert lenses", "RAG", "debate", "research invention", "experiments"],
        "source_url": "file://docs/architecture/expert-lens-rag-debate-harness.md",
    }


def _default_source_chunks(signal_context: dict) -> list[dict]:
    return [
        {
            "chunk_id": "local_architecture_doc_chunk_0",
            "document_id": "docs/architecture/expert-lens-rag-debate-harness.md",
            "source_url": "file://docs/architecture/expert-lens-rag-debate-harness.md",
            "title": "Expert Lens RAG + Debate Harness architecture",
            "text": signal_context["summary"],
        }
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description="Run one Expert Lens RAG + Debate depth iteration.")
    parser.add_argument("--signal-json", type=Path, help="Optional signal_context JSON file.")
    parser.add_argument("--artifact-dir", type=Path, default=Path("artifacts/evaluations"))
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--iteration-id", default=None)
    parser.add_argument("--mode", default="dynamic", help="AI mode passed to run_ai_json_agent, e.g. dynamic, vertex_gemini, off.")
    parser.add_argument("--timeout", type=float, default=180.0)
    parser.add_argument("--min-lenses", type=int, default=3)
    parser.add_argument("--max-lenses", type=int, default=6)
    parser.add_argument("--loop-iterations", type=int, default=1)
    parser.add_argument("--collect-expert-corpus", action="store_true", help="Fetch public expert corpus pages before running the depth iteration.")
    parser.add_argument("--max-corpus-sources", type=int, default=24)
    parser.add_argument("--expand-openalex-papers", action="store_true", help="Add OpenAlex publication documents to the expert corpus before running.")
    parser.add_argument("--max-papers-per-lens", type=int, default=5)
    args = parser.parse_args()

    signal_context = json.loads(args.signal_json.read_text(encoding="utf-8")) if args.signal_json else _default_signal_context()
    profiles = load_expert_lens_profiles()
    if args.collect_expert_corpus:
        corpus = collect_expert_corpus_documents(
            profiles=profiles,
            artifact_dir=args.artifact_dir,
            max_sources=args.max_corpus_sources,
        )
    else:
        corpus = build_expert_corpus_seed(profiles=profiles)
        corpus["status"] = "seed_only"
        corpus["failures"] = []
    if args.expand_openalex_papers:
        expanded = expand_expert_corpus_with_openalex_papers(
            corpus,
            profiles=profiles,
            max_papers_per_lens=args.max_papers_per_lens,
        )
        corpus = {
            **expanded,
            "failures": [*(corpus.get("failures") or []), *(expanded.get("failures") or [])],
        }
    run_id = args.run_id or new_run_id("expert_lens_depth_iteration")
    iteration_id = args.iteration_id or run_id
    source_document_chunks = [
        *_default_source_chunks(signal_context),
        *build_source_chunks_from_expert_corpus(corpus["expert_corpus_documents"], max_chunks=80),
    ]
    if args.loop_iterations > 1:
        result = run_expert_lens_depth_loop(
            signal_context=signal_context,
            profiles=profiles,
            expert_corpus_documents=corpus["expert_corpus_documents"],
            source_document_chunks=source_document_chunks,
            idea_signatures=corpus["expert_idea_signatures"],
            artifact_dir=args.artifact_dir,
            run_id=run_id,
            iteration_prefix=iteration_id,
            mode=args.mode,
            timeout=args.timeout,
            min_lenses=args.min_lenses,
            max_lenses=args.max_lenses,
            max_iterations=args.loop_iterations,
        )
    else:
        result = run_expert_lens_depth_iteration(
            signal_context=signal_context,
            profiles=profiles,
            expert_corpus_documents=corpus["expert_corpus_documents"],
            source_document_chunks=source_document_chunks,
            idea_signatures=corpus["expert_idea_signatures"],
            artifact_dir=args.artifact_dir,
            run_id=run_id,
            iteration_id=iteration_id,
            mode=args.mode,
            timeout=args.timeout,
            min_lenses=args.min_lenses,
            max_lenses=args.max_lenses,
        )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["status"] == "pass" else 2


if __name__ == "__main__":
    raise SystemExit(main())
