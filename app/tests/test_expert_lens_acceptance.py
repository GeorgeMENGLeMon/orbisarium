from __future__ import annotations

import json
from pathlib import Path

from getinfo.runtime.expert_lens_acceptance import run_expert_lens_acceptance


def _rich_text(label: str, repeats: int = 70) -> str:
    return " ".join(f"{label} mechanism experiment transfer falsification evidence {i}" for i in range(repeats))


def _strong_experiment(index: int) -> dict[str, object]:
    return {
        "title": f"Combined experiment {index}",
        "dataset": "curated benchmark slice",
        "baseline": "neutral baseline",
        "metric": "falsifiable experiment specificity",
        "code_plan": "implement runner, trace logger, and ablation switch",
        "model_or_system": "shared-context expert lens workflow",
        "compute_estimate": "small VPS or local workstation",
        "minimal_experiment": "run ten signals through baseline and expert lens workflow",
        "expected_result": "expert lens workflow produces more falsifiable experiments",
        "falsification": "fails if experiments are not more specific than baseline",
    }


def _lens_output(lens_id: str, marker: str) -> dict[str, object]:
    return {
        "lens_id": lens_id,
        "answer_markdown": _rich_text(marker),
        "key_claims": [{"claim": f"{marker} claim {i}", "evidence_ids": [f"ev_{i}"]} for i in range(5)],
        "research_hypotheses": [{"hypothesis": f"{marker} hypothesis {i}", "falsification": "ablation"} for i in range(3)],
        "experiment_ideas": [{"title": f"{marker} experiment {i}", "metric": "transfer delta"} for i in range(3)],
        "method_transfer": [{"from": marker, "to": "new domain"} for _ in range(3)],
        "cognitive_operator_output": {
            "operator_id": f"{lens_id}_operator",
            "research_object": f"{marker} operator-specific research object",
            "operator_steps": [
                f"retrieve {marker} corpus",
                f"derive {marker} research object",
                f"test {marker} with falsifiable experiment",
            ],
            "unique_contribution": f"{marker} contributes a distinct operator beyond the neutral baseline.",
            "experiment_shape": f"{marker} experiment with data, baseline, metric, and trace.",
            "falsification": f"{marker} fails if it does not improve specificity or evidence grounding.",
        },
        "blind_spots": [{"risk": "negative results missing"}, {"risk": "benchmark leakage"}, {"risk": "weak corpus"}],
        "source_urls": ["https://example.com/source", "https://example.com/paper", "https://example.com/code"],
        "uncertainty": "medium; needs continued evidence backfill",
    }


def _write_expert_lens_run(runtime: Path, run_id: str = "expert_lens_acceptance_run") -> Path:
    run_dir = runtime / "artifacts" / "runs" / "2026-06-13" / run_id
    depth_dir = run_dir / "expert-lens-depth-run" / "iter_acceptance"
    eval_dir = run_dir / "expert-lens-depth-loop"
    depth_dir.mkdir(parents=True)
    eval_dir.mkdir(parents=True)
    lens_outputs = [
        _lens_output("minimal_builder_systems_lens", "builder alpha"),
        _lens_output("world_model_causal_lens", "causal beta"),
        _lens_output("representation_ablation_lens", "ablation gamma"),
    ]
    debate_output = {
        "consensus": [{"point": f"consensus {i}"} for i in range(3)],
        "disagreement": [{"axis": f"axis {i}"} for i in range(2)],
        "blind_spots": [{"risk": f"risk {i}"} for i in range(3)],
        "hat_swapping_risks": [{"risk": f"hat {i}"} for i in range(2)],
        "combined_experiments": [_strong_experiment(0), _strong_experiment(1), _strong_experiment(2)],
        "operator_contribution_matrix": [
            {"lens_id": item["lens_id"], "operator": f"{item['lens_id']}_operator", "added_beyond_baseline": "distinct research object", "survived_critique": True}
            for item in lens_outputs
        ],
        "winning_lens_contributions": [{"lens": f"lens {i}", "contribution": "specific method"} for i in range(3)],
        "rejected_lens_claims": [{"claim": f"weak {i}", "reason": "unsupported"} for i in range(2)],
        "critic_score": {
            "novelty": 9.7,
            "experiment_specificity": 9.8,
            "falsifiability": 9.7,
            "method_transfer": 9.6,
            "evidence_grounding": 9.6,
            "personal_research_fit": 9.5,
        },
        "next_exploration_tasks": [{"task": f"search {i}", "why": "close evidence gap"} for i in range(4)],
    }
    analysis_artifact = {
        "research_problem_reframe": _rich_text("problem", 20),
        "novelty_gap_map": [{"gap": f"gap {i}"} for i in range(5)],
        "invention_hypotheses": [{"hypothesis": f"h{i}", "falsification": "ablation"} for i in range(5)],
        "experiment_blueprints": debate_output["combined_experiments"],
        "implementation_path": [{"step": f"step {i}"} for i in range(5)],
        "method_transfer_candidates": [{"pattern": f"pattern {i}", "target": "new domain"} for i in range(3)],
        "cognitive_operator_outputs": [item["cognitive_operator_output"] for item in lens_outputs],
        "operator_contribution_matrix": debate_output["operator_contribution_matrix"],
        "failure_modes": [{"mode": f"failure {i}", "test": "negative control"} for i in range(3)],
        "personal_research_fit": _rich_text("personal", 20),
        "next_exploration_tasks": debate_output["next_exploration_tasks"],
        "lens_trace": {"source_lens_ids": [item["lens_id"] for item in lens_outputs]},
        "source_urls": ["https://example.com/source", "https://example.com/paper"],
    }
    state = {
        "workflow": {
            "lens_packets": [{"lens_id": item["lens_id"]} for item in lens_outputs],
            "signal_context": {"title": "Expert lens signal", "source_url": "https://example.com/source"},
        },
        "neutral_output": {
            "answer_markdown": _rich_text("neutral"),
            "key_claims": list(range(5)),
            "research_hypotheses": list(range(3)),
            "experiment_ideas": list(range(2)),
            "missing_evidence": ["negative results"],
            "source_urls": ["https://example.com/source", "https://example.com/paper"],
            "uncertainty": "medium",
        },
        "lens_outputs": lens_outputs,
        "debate_output": debate_output,
        "analysis_artifact": analysis_artifact,
        "expert_corpus_documents": [
            {
                "document_id": f"{lens_id}_doc_{i}",
                "lens_id": lens_id,
                "document_type": ["paper", "blog", "talk", "github"][i % 4],
                "trust_tier": "official" if i == 0 else "primary",
                "source_url": f"https://example.com/{lens_id}/{i}",
                "title": f"{lens_id} doc {i}",
                "text": _rich_text(lens_id, 5),
            }
            for lens_id in ["minimal_builder_systems_lens", "world_model_causal_lens", "representation_ablation_lens"]
            for i in range(8)
        ],
        "source_document_chunks": [
            {
                "chunk_id": f"chunk_{i}",
                "document_id": f"doc_{i}",
                "source_url": f"https://example.com/source/{i % 5}",
                "title": f"Source chunk {i}",
                "text": _rich_text(f"chunk {i}", 4),
            }
            for i in range(16)
        ],
        "idea_signatures": [{"lens_id": item["lens_id"]} for item in lens_outputs],
        "loop_history": [
            {"status": "completed", "completed_tasks": ["a", "b"], "new_evidence_ids": ["ev1", "ev2"], "score_delta": 1.0}
            for _ in range(3)
        ],
        "execution_trace": [
            {"event": "ai_agent.completed", "agent_id": "neutral_frontier_researcher_baseline", "status": "pass"},
            *[
                {"event": "ai_agent.completed", "agent_id": "expert_lens_worker", "lens_id": item["lens_id"], "status": "pass"}
                for item in lens_outputs
            ],
            {"event": "ai_agent.completed", "agent_id": "expert_lens_cross_debate_critic", "status": "pass"},
        ],
    }
    state_path = depth_dir / "state.json"
    state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    evaluation = {
        "rubric_id": "expert_lens_depth_9_5_v1",
        "target_score": 9.5,
        "pass_policy": "all_dimensions_must_pass",
        "overall_score": 10.0,
        "average_score": 10.0,
        "status": "pass",
        "dimensions": [
            {"dimension": name, "score": 10.0, "target_score": 9.5, "status": "pass", "blockers": []}
            for name in [
                "expert_corpus_coverage",
                "source_document_grounding",
                "neutral_baseline_quality",
                "lens_research_invention",
                "lens_distinctiveness",
                "cross_lens_debate_quality",
                "analysis_artifact_depth",
                "experiment_blueprint_specificity",
                "loop_closure",
                "live_execution_trace",
                "non_attribution_safety",
            ]
        ],
        "next_loop_tasks": [],
    }
    evaluation_path = eval_dir / "iter_acceptance.json"
    evaluation_path.write_text(json.dumps(evaluation, ensure_ascii=False, indent=2), encoding="utf-8")
    (run_dir / "expert-lens-debate.json").write_text(
        json.dumps(
            {
                "status": "pass",
                "run_id": run_id,
                "iteration_id": "iter_acceptance",
                "overall_score": 10.0,
                "average_score": 10.0,
                "lens_count": 3,
                "combined_experiment_count": 3,
                "provider_status": "ready",
                "blocked_reason": "",
                "next_exploration_task_count": 4,
                "state_path": str(state_path),
                "evaluation_path": str(evaluation_path),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return run_dir


def test_expert_lens_acceptance_writes_pass_artifact(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    run_dir = _write_expert_lens_run(runtime)

    result = run_expert_lens_acceptance(
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "portable_pc"},
        timestamp="2026-06-13T10:10:00Z",
        run_id=run_dir.name,
        min_lenses=3,
        min_combined_experiments=3,
        min_overall_score=9.5,
    )

    assert result["status"] == "pass"
    assert result["runArtifactDir"] == str(run_dir)
    checks = {check["id"]: check["status"] for check in result["checks"]}
    assert checks == {
        "expert_lens.summary": "pass",
        "expert_lens.evaluation": "pass",
        "expert_lens.state": "pass",
        "expert_lens.lens_outputs": "pass",
        "expert_lens.debate": "pass",
        "expert_lens.analysis_artifact": "pass",
        "expert_lens.execution_trace": "pass",
    }
    persisted = json.loads(Path(result["artifactPath"]).read_text(encoding="utf-8"))
    assert persisted["summary"]["lensCount"] == 3
    assert persisted["summary"]["combinedExperimentCount"] == 3
    assert persisted["summary"]["providerStatus"] == "ready"


def test_expert_lens_acceptance_fails_when_summary_pass_but_state_is_shallow(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    run_dir = _write_expert_lens_run(runtime, run_id="shallow_expert_lens_run")
    state_path = run_dir / "expert-lens-depth-run" / "iter_acceptance" / "state.json"
    state = json.loads(state_path.read_text(encoding="utf-8"))
    state["lens_outputs"] = [{"lens_id": "minimal_builder_systems_lens", "answer_markdown": "Looks useful."}]
    state["debate_output"]["combined_experiments"] = []
    state_path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")

    result = run_expert_lens_acceptance(
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "portable_pc"},
        timestamp="2026-06-13T10:11:00Z",
        run_id=run_dir.name,
        min_lenses=3,
        min_combined_experiments=3,
        min_overall_score=9.5,
    )

    assert result["status"] == "fail"
    checks = {check["id"]: check for check in result["checks"]}
    assert checks["expert_lens.lens_outputs"]["status"] == "fail"
    assert "lens outputs below" in checks["expert_lens.lens_outputs"]["reason"]
    assert checks["expert_lens.debate"]["status"] == "fail"


def test_expert_lens_acceptance_requires_cognitive_operator_artifacts(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    run_dir = _write_expert_lens_run(runtime, run_id="operator_missing_expert_lens_run")
    state_path = run_dir / "expert-lens-depth-run" / "iter_acceptance" / "state.json"
    state = json.loads(state_path.read_text(encoding="utf-8"))
    for output in state["lens_outputs"]:
        output.pop("cognitive_operator_output", None)
    state["debate_output"].pop("operator_contribution_matrix", None)
    state["analysis_artifact"].pop("cognitive_operator_outputs", None)
    state["analysis_artifact"].pop("operator_contribution_matrix", None)
    state_path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")

    result = run_expert_lens_acceptance(
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "portable_pc"},
        timestamp="2026-06-13T10:12:00Z",
        run_id=run_dir.name,
        min_lenses=3,
        min_combined_experiments=3,
        min_overall_score=9.5,
    )

    assert result["status"] == "fail"
    checks = {check["id"]: check for check in result["checks"]}
    assert checks["expert_lens.lens_outputs"]["status"] == "fail"
    assert "cognitive_operator_output missing operator_id" in checks["expert_lens.lens_outputs"]["reason"]
    assert checks["expert_lens.debate"]["status"] == "fail"
    assert "operator_contribution_matrix below" in checks["expert_lens.debate"]["reason"]
    assert checks["expert_lens.analysis_artifact"]["status"] == "fail"
    assert "cognitive_operator_outputs" in checks["expert_lens.analysis_artifact"]["reason"]
