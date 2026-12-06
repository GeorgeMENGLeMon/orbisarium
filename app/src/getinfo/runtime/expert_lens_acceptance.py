from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Mapping

from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.utils import utc_now, write_json


def _artifact_stamp(timestamp: str) -> str:
    return re.sub(r"[-:]", "", timestamp).replace("+00:00", "Z").replace(".", "")


def _status(checks: list[dict[str, Any]]) -> str:
    return "fail" if any(check.get("status") == "fail" for check in checks) else "pass"


def _pass(check_id: str, **payload: Any) -> dict[str, Any]:
    return {"id": check_id, "status": "pass", **payload}


def _fail(check_id: str, reason: str, **payload: Any) -> dict[str, Any]:
    return {"id": check_id, "status": "fail", "reason": reason, **payload}


def _load_json(path: Path | None) -> dict[str, Any]:
    if path is None or not path.exists():
        return {"_load_error": "missing"}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return {"_load_error": exc.__class__.__name__}
    return payload if isinstance(payload, dict) else {"_load_error": "not_object"}


def _run_dir_candidates(artifact_root: Path, *, run_id: str | None = None) -> list[Path]:
    if not artifact_root.exists():
        return []
    dirs = [path.parent for path in artifact_root.glob("*/*/expert-lens-debate.json")]
    if run_id:
        dirs = [path for path in dirs if path.name == run_id]
    return sorted(dirs, key=lambda path: (path / "expert-lens-debate.json").stat().st_mtime, reverse=True)


def _latest_run_dir(artifact_root: Path, *, run_id: str | None = None) -> Path | None:
    candidates = _run_dir_candidates(artifact_root, run_id=run_id)
    return candidates[0] if candidates else None


def _resolve_artifact_path(raw: Any, *, run_dir: Path | None) -> Path | None:
    if not raw:
        return None
    path = Path(str(raw))
    if path.is_absolute():
        return path
    if run_dir is not None:
        candidate = (run_dir.parent.parent.parent / path).resolve()
        if candidate.exists():
            return candidate
        candidate = (run_dir / path).resolve()
        if candidate.exists():
            return candidate
    return path


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _text_size(value: Any) -> int:
    if isinstance(value, str):
        return len(value.strip())
    if isinstance(value, dict):
        return sum(_text_size(item) for item in value.values())
    if isinstance(value, list):
        return sum(_text_size(item) for item in value)
    return 0


def _check_summary(
    summary: dict[str, Any],
    summary_path: Path | None,
    *,
    min_lenses: int,
    min_combined_experiments: int,
    min_overall_score: float,
) -> dict[str, Any]:
    if summary_path is None or not summary_path.exists():
        return _fail("expert_lens.summary", "expert-lens-debate.json is missing")
    if summary.get("_load_error"):
        return _fail("expert_lens.summary", f"summary could not be loaded: {summary['_load_error']}", path=str(summary_path))
    failures: list[str] = []
    if summary.get("status") != "pass":
        failures.append("status is not pass")
    if int(summary.get("lens_count") or 0) < min_lenses:
        failures.append(f"lens_count below {min_lenses}")
    if int(summary.get("combined_experiment_count") or 0) < min_combined_experiments:
        failures.append(f"combined_experiment_count below {min_combined_experiments}")
    if float(summary.get("overall_score") or 0) < min_overall_score:
        failures.append(f"overall_score below {min_overall_score}")
    payload = {
        "path": str(summary_path),
        "lensCount": int(summary.get("lens_count") or 0),
        "combinedExperimentCount": int(summary.get("combined_experiment_count") or 0),
        "overallScore": float(summary.get("overall_score") or 0),
        "providerStatus": summary.get("provider_status") or "",
        "blockedReason": summary.get("blocked_reason") or "",
        "nextAction": summary.get("next_action") or "",
    }
    if failures:
        return _fail("expert_lens.summary", "; ".join(failures), **payload)
    return _pass("expert_lens.summary", **payload)


def _check_evaluation(evaluation: dict[str, Any], evaluation_path: Path | None, *, min_overall_score: float) -> dict[str, Any]:
    if evaluation_path is None or not evaluation_path.exists():
        return _fail("expert_lens.evaluation", "evaluation_path is missing or unreadable")
    if evaluation.get("_load_error"):
        return _fail("expert_lens.evaluation", f"evaluation could not be loaded: {evaluation['_load_error']}", path=str(evaluation_path))
    dimensions = _as_list(evaluation.get("dimensions"))
    failing = [str(item.get("dimension") or item.get("id") or "unknown") for item in dimensions if isinstance(item, dict) and item.get("status") != "pass"]
    if evaluation.get("status") != "pass" or float(evaluation.get("overall_score") or 0) < min_overall_score or failing:
        return _fail(
            "expert_lens.evaluation",
            "evaluation did not pass all dimensions",
            path=str(evaluation_path),
            overallScore=float(evaluation.get("overall_score") or 0),
            failingDimensions=failing,
        )
    return _pass(
        "expert_lens.evaluation",
        path=str(evaluation_path),
        overallScore=float(evaluation.get("overall_score") or 0),
        dimensionCount=len(dimensions),
    )


def _check_state(state: dict[str, Any], state_path: Path | None, *, min_lenses: int) -> dict[str, Any]:
    if state_path is None or not state_path.exists():
        return _fail("expert_lens.state", "state_path is missing or unreadable")
    if state.get("_load_error"):
        return _fail("expert_lens.state", f"state could not be loaded: {state['_load_error']}", path=str(state_path))
    workflow = state.get("workflow") if isinstance(state.get("workflow"), dict) else {}
    lens_packets = _as_list(workflow.get("lens_packets"))
    if len(lens_packets) < min_lenses:
        return _fail("expert_lens.state", f"workflow lens_packets below {min_lenses}", path=str(state_path), lensPacketCount=len(lens_packets))
    required = ["neutral_output", "lens_outputs", "debate_output", "analysis_artifact", "expert_corpus_documents", "source_document_chunks"]
    missing = [key for key in required if not state.get(key)]
    if missing:
        return _fail("expert_lens.state", f"state missing {', '.join(missing)}", path=str(state_path))
    return _pass("expert_lens.state", path=str(state_path), lensPacketCount=len(lens_packets))


def _check_lens_outputs(state: dict[str, Any], *, min_lenses: int) -> dict[str, Any]:
    outputs = [item for item in _as_list(state.get("lens_outputs")) if isinstance(item, dict)]
    failures: list[str] = []
    if len(outputs) < min_lenses:
        failures.append(f"lens outputs below {min_lenses}")
    for output in outputs:
        lens_id = str(output.get("lens_id") or "unknown")
        for field, minimum in {
            "key_claims": 5,
            "research_hypotheses": 3,
            "experiment_ideas": 2,
            "method_transfer": 2,
            "blind_spots": 2,
            "source_urls": 2,
        }.items():
            if len(_as_list(output.get(field))) < minimum:
                failures.append(f"{lens_id} {field} below {minimum}")
        if _text_size(output.get("answer_markdown")) < 1200:
            failures.append(f"{lens_id} answer_markdown too short")
        if not str(output.get("uncertainty") or "").strip():
            failures.append(f"{lens_id} missing uncertainty")
        operator_output = output.get("cognitive_operator_output") if isinstance(output.get("cognitive_operator_output"), dict) else {}
        for field in [
            "operator_id",
            "research_object",
            "unique_contribution",
            "experiment_shape",
            "falsification",
        ]:
            if not str(operator_output.get(field) or "").strip():
                failures.append(f"{lens_id} cognitive_operator_output missing {field}")
        if len(_as_list(operator_output.get("operator_steps"))) < 3:
            failures.append(f"{lens_id} cognitive_operator_output operator_steps below 3")
    if failures:
        return _fail("expert_lens.lens_outputs", "; ".join(failures[:8]), lensOutputCount=len(outputs))
    return _pass("expert_lens.lens_outputs", lensOutputCount=len(outputs))


def _check_debate(state: dict[str, Any], *, min_combined_experiments: int) -> dict[str, Any]:
    debate = state.get("debate_output") if isinstance(state.get("debate_output"), dict) else {}
    failures: list[str] = []
    required_counts = {
        "consensus": 3,
        "disagreement": 2,
        "blind_spots": 3,
        "combined_experiments": min_combined_experiments,
        "operator_contribution_matrix": min_combined_experiments,
        "winning_lens_contributions": 3,
        "rejected_lens_claims": 2,
        "next_exploration_tasks": 3,
    }
    for field, minimum in required_counts.items():
        if len(_as_list(debate.get(field))) < minimum:
            failures.append(f"{field} below {minimum}")
    experiments = _as_list(debate.get("combined_experiments"))
    experiment_failures = _experiment_specificity_failures(experiments)
    failures.extend(experiment_failures)
    if failures:
        return _fail("expert_lens.debate", "; ".join(failures[:8]), combinedExperimentCount=len(experiments))
    return _pass("expert_lens.debate", combinedExperimentCount=len(experiments))


def _experiment_specificity_failures(experiments: list[Any]) -> list[str]:
    failures: list[str] = []
    required = ["dataset", "baseline", "metric", "code_plan", "compute_estimate", "minimal_experiment", "falsification"]
    for index, experiment in enumerate(experiments):
        if not isinstance(experiment, dict):
            failures.append(f"experiment[{index}] not object")
            continue
        missing = [field for field in required if not str(experiment.get(field) or "").strip()]
        if missing:
            failures.append(f"experiment[{index}] missing {', '.join(missing)}")
    return failures


def _check_analysis_artifact(state: dict[str, Any], *, min_combined_experiments: int) -> dict[str, Any]:
    artifact = state.get("analysis_artifact") if isinstance(state.get("analysis_artifact"), dict) else {}
    required = [
        "research_problem_reframe",
        "novelty_gap_map",
        "invention_hypotheses",
        "experiment_blueprints",
        "implementation_path",
        "method_transfer_candidates",
        "cognitive_operator_outputs",
        "operator_contribution_matrix",
        "failure_modes",
        "personal_research_fit",
        "next_exploration_tasks",
        "lens_trace",
    ]
    missing = [field for field in required if not artifact.get(field)]
    failures = list(missing)
    if len(_as_list(artifact.get("experiment_blueprints"))) < min_combined_experiments:
        failures.append(f"experiment_blueprints below {min_combined_experiments}")
    if len(_as_list(artifact.get("invention_hypotheses") or artifact.get("hypotheses"))) < 3:
        failures.append("invention_hypotheses below 3")
    if _text_size(artifact) < 3000:
        failures.append("analysis artifact too shallow")
    if failures:
        return _fail("expert_lens.analysis_artifact", "missing or weak artifact fields: " + ", ".join(failures[:8]))
    return _pass("expert_lens.analysis_artifact", textSize=_text_size(artifact))


def _check_execution_trace(state: dict[str, Any], *, min_lenses: int) -> dict[str, Any]:
    trace = [item for item in _as_list(state.get("execution_trace")) if isinstance(item, dict)]
    agent_ids = [str(item.get("agent_id") or "") for item in trace]
    fallback = [item for item in trace if str(item.get("status") or item.get("_ai", {}).get("status") or "").startswith("skipped")]
    worker_calls = sum(1 for agent_id in agent_ids if agent_id == "expert_lens_worker")
    failures: list[str] = []
    if "neutral_frontier_researcher_baseline" not in agent_ids:
        failures.append("missing neutral baseline call")
    if "expert_lens_cross_debate_critic" not in agent_ids:
        failures.append("missing cross debate critic call")
    if worker_calls < min_lenses:
        failures.append(f"expert lens worker calls below {min_lenses}")
    if fallback:
        failures.append("execution trace contains fallback/skipped calls")
    if failures:
        return _fail("expert_lens.execution_trace", "; ".join(failures), callCount=len(trace))
    return _pass("expert_lens.execution_trace", callCount=len(trace), workerCalls=worker_calls)


def run_expert_lens_acceptance(
    *,
    profile_name: str | None = None,
    env: Mapping[str, str] | None = None,
    repo_root: str | Path | None = None,
    run_id: str | None = None,
    timestamp: str | None = None,
    min_lenses: int = 3,
    min_combined_experiments: int = 3,
    min_overall_score: float = 9.5,
) -> dict[str, Any]:
    repo = Path(repo_root or ".").expanduser().resolve()
    profile = resolve_runtime_profile(profile_name=profile_name, env=env, repo_root=repo)
    created_at = timestamp or utc_now()
    run_dir = _latest_run_dir(profile.paths["artifacts"], run_id=run_id)
    summary_path = run_dir / "expert-lens-debate.json" if run_dir else None
    summary = _load_json(summary_path)
    state_path = _resolve_artifact_path(summary.get("state_path"), run_dir=run_dir)
    evaluation_path = _resolve_artifact_path(summary.get("evaluation_path"), run_dir=run_dir)
    state = _load_json(state_path)
    evaluation = _load_json(evaluation_path)
    checks = [
        _check_summary(
            summary,
            summary_path,
            min_lenses=min_lenses,
            min_combined_experiments=min_combined_experiments,
            min_overall_score=min_overall_score,
        ),
        _check_evaluation(evaluation, evaluation_path, min_overall_score=min_overall_score),
        _check_state(state, state_path, min_lenses=min_lenses),
        _check_lens_outputs(state, min_lenses=min_lenses),
        _check_debate(state, min_combined_experiments=min_combined_experiments),
        _check_analysis_artifact(state, min_combined_experiments=min_combined_experiments),
        _check_execution_trace(state, min_lenses=min_lenses),
    ]
    artifact_path = profile.paths["home"] / "artifacts" / "deployment" / f"expert-lens-acceptance-{_artifact_stamp(created_at)}.json"
    result = {
        "schemaVersion": 1,
        "status": _status(checks),
        "createdAt": created_at,
        "profile": profile.name,
        "repo": str(repo),
        "home": str(profile.paths["home"]),
        "requestedRunId": run_id,
        "runArtifactDir": str(run_dir) if run_dir else "",
        "checks": checks,
        "summary": {
            "lensCount": int(summary.get("lens_count") or 0),
            "combinedExperimentCount": int(summary.get("combined_experiment_count") or 0),
            "overallScore": float(summary.get("overall_score") or 0),
            "providerStatus": summary.get("provider_status") or "",
            "blockedReason": summary.get("blocked_reason") or "",
            "nextAction": summary.get("next_action") or "",
            "statePath": str(state_path) if state_path else "",
            "evaluationPath": str(evaluation_path) if evaluation_path else "",
        },
        "artifactPath": str(artifact_path),
    }
    write_json(artifact_path, result)
    return result


def _resolve_artifact_path(raw: Any, *, run_dir: Path | None) -> Path | None:
    if not raw:
        return None
    path = Path(str(raw))
    if path.is_absolute():
        return path
    candidates: list[Path] = []
    if run_dir is not None:
        candidates.extend([(run_dir.parent.parent.parent / path).resolve(), (run_dir / path).resolve()])
    candidates.append(path)
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0] if candidates else path
