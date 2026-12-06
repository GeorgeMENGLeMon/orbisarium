from __future__ import annotations

import argparse
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from getinfo.experiments.hotpotqa_experiment import (
    load_hotpotqa_experiment_request,
)
from getinfo.experiments.hotpotqa_runner import (
    HotpotQAEvaluation,
    HotpotQAExecution,
    HotpotQAModelDriver,
    cpa_driver_for_hotpotqa_request,
    evaluate_hotpotqa_execution,
    execute_hotpotqa_request,
)


@dataclass(frozen=True, slots=True)
class HotpotQAWorkerOutcome:
    status: str
    exit_code: int
    execution: HotpotQAExecution
    evaluation: HotpotQAEvaluation | None
    receipt_path: Path


@dataclass(frozen=True, slots=True)
class HotpotQAPredictionOutcome:
    status: str
    exit_code: int
    execution: HotpotQAExecution
    receipt_path: Path


@dataclass(frozen=True, slots=True)
class HotpotQAEvaluationOutcome:
    status: str
    exit_code: int
    evaluation: HotpotQAEvaluation
    receipt_path: Path


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _write_immutable_json(path: Path, payload: object) -> None:
    content = (
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.read_bytes() != content:
            raise ValueError(f"immutable HotpotQA worker receipt differs: {path}")
        return
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes(content)
    temporary.replace(path)


def _gold_path_from_request(request_path: Path) -> Path:
    experiment = load_hotpotqa_experiment_request(request_path)
    manifest = json.loads(
        experiment.benchmark_manifest_path.read_text(encoding="utf-8")
    )
    artifacts = manifest.get("artifacts") if isinstance(manifest, dict) else None
    gold = artifacts.get("gold") if isinstance(artifacts, dict) else None
    relative = Path(str(gold.get("file") or "")) if isinstance(gold, dict) else Path()
    if not relative.name or relative.is_absolute() or ".." in relative.parts:
        raise ValueError("HotpotQA evaluator-only gold path is invalid")
    return experiment.benchmark_manifest_path.parent / relative


def run_hotpotqa_prediction_worker(
    *,
    request_path: Path,
    output_dir: Path,
    driver: HotpotQAModelDriver | None = None,
    env: Mapping[str, str] | None = None,
    now: Callable[[], str] = _utc_now,
) -> HotpotQAPredictionOutcome:
    request_path = Path(request_path).resolve()
    experiment = load_hotpotqa_experiment_request(request_path)
    output_dir = Path(output_dir).resolve()
    if not request_path.is_relative_to(output_dir):
        raise ValueError("HotpotQA request must be inside the prediction bundle root")
    gold_path = _gold_path_from_request(request_path)
    if gold_path.exists() or gold_path.is_symlink():
        raise ValueError(
            "HotpotQA prediction bundle must not contain evaluator-only gold"
        )
    output_dir.mkdir(parents=True, exist_ok=True)
    execution_dir = output_dir / "execution"
    receipt_path = output_dir / "prediction-receipt.json"
    if execution_dir.exists() or receipt_path.exists():
        raise ValueError("HotpotQA prediction bundle already contains result artifacts")
    selected_driver = driver or cpa_driver_for_hotpotqa_request(
        request_path=request_path,
        env=env,
    )
    started_at = now()
    execution = execute_hotpotqa_request(
        request_path=request_path,
        output_dir=execution_dir,
        driver=selected_driver,
    )
    finished_at = now()
    exit_code = 0 if execution.status == "completed" else 2
    _write_immutable_json(
        receipt_path,
        {
            "schema_version": 1,
            "worker": "getinfo-hotpotqa-prediction-v1",
            "phase": "prediction_only",
            "status": execution.status,
            "failure_kind": execution.failure_kind,
            "request_id": experiment.request_id,
            "request_sha256": experiment.request_sha256,
            "execution_sha256": execution.manifest_sha256,
            "evaluator_invoked": False,
            "gold_artifact_present_before_execution": False,
            "gold_artifact_path": str(gold_path.relative_to(output_dir)),
            "started_at": started_at,
            "finished_at": finished_at,
            "exit_code": exit_code,
        },
    )
    return HotpotQAPredictionOutcome(
        status=execution.status,
        exit_code=exit_code,
        execution=execution,
        receipt_path=receipt_path,
    )


def run_hotpotqa_evaluation_worker(
    *,
    execution_manifest_path: Path,
    output_dir: Path,
    now: Callable[[], str] = _utc_now,
) -> HotpotQAEvaluationOutcome:
    execution_manifest_path = Path(execution_manifest_path).resolve()
    output_dir = Path(output_dir).resolve()
    bundle_root = execution_manifest_path.parent.parent
    if not execution_manifest_path.is_relative_to(bundle_root):
        raise ValueError("HotpotQA execution manifest must remain inside its bundle")
    if not output_dir.is_relative_to(bundle_root):
        raise ValueError("HotpotQA evaluation output must remain inside the bundle")
    receipt_path = bundle_root / "evaluation-receipt.json"
    result_path = output_dir / "result.json"
    if output_dir.exists() or receipt_path.exists():
        raise ValueError("HotpotQA evaluation bundle already contains result artifacts")
    started_at = now()
    evaluation = evaluate_hotpotqa_execution(
        execution_manifest_path=execution_manifest_path,
        output_path=result_path,
    )
    finished_at = now()
    _write_immutable_json(
        receipt_path,
        {
            "schema_version": 1,
            "worker": "getinfo-hotpotqa-evaluator-v1",
            "phase": "evaluation_only",
            "status": evaluation.status,
            "execution_sha256": evaluation.payload["execution_sha256"],
            "evaluation_sha256": evaluation.result_sha256,
            "model_provider_invoked": False,
            "started_at": started_at,
            "finished_at": finished_at,
            "exit_code": 0,
        },
    )
    return HotpotQAEvaluationOutcome(
        status=evaluation.status,
        exit_code=0,
        evaluation=evaluation,
        receipt_path=receipt_path,
    )


def run_hotpotqa_worker(
    *,
    request_path: Path,
    output_dir: Path,
    driver: HotpotQAModelDriver | None = None,
    env: Mapping[str, str] | None = None,
    now: Callable[[], str] = _utc_now,
) -> HotpotQAWorkerOutcome:
    request_path = Path(request_path).resolve()
    experiment = load_hotpotqa_experiment_request(request_path)
    if experiment.external_live_promotion_allowed:
        raise ValueError(
            "production HotpotQA requires separate prediction and evaluation workers"
        )
    output_dir = Path(output_dir).resolve()
    if not request_path.is_relative_to(output_dir):
        raise ValueError("HotpotQA request must be inside the worker bundle root")
    output_dir.mkdir(parents=True, exist_ok=True)
    result_paths = (
        output_dir / "execution",
        output_dir / "evaluation",
        output_dir / "worker-receipt.json",
    )
    if any(path.exists() for path in result_paths):
        raise ValueError("HotpotQA worker bundle already contains result artifacts")
    selected_driver = driver or cpa_driver_for_hotpotqa_request(
        request_path=request_path,
        env=env,
    )
    started_at = now()
    execution = execute_hotpotqa_request(
        request_path=request_path,
        output_dir=output_dir / "execution",
        driver=selected_driver,
    )
    evaluation: HotpotQAEvaluation | None = None
    if execution.status == "completed":
        evaluation = evaluate_hotpotqa_execution(
            execution_manifest_path=execution.manifest_path,
            output_path=output_dir / "evaluation" / "result.json",
        )
    finished_at = now()
    status = execution.status
    exit_code = 0 if status == "completed" and evaluation is not None else 2
    receipt_path = output_dir / "worker-receipt.json"
    _write_immutable_json(
        receipt_path,
        {
            "schema_version": 1,
            "worker": "getinfo-hotpotqa-external-v1",
            "status": status,
            "failure_kind": execution.failure_kind,
            "request_id": experiment.request_id,
            "request_sha256": experiment.request_sha256,
            "execution_sha256": execution.manifest_sha256,
            "evaluation_sha256": (
                evaluation.result_sha256 if evaluation is not None else None
            ),
            "started_at": started_at,
            "finished_at": finished_at,
            "exit_code": exit_code,
        },
    )
    return HotpotQAWorkerOutcome(
        status=status,
        exit_code=exit_code,
        execution=execution,
        evaluation=evaluation,
        receipt_path=receipt_path,
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run one phase of a frozen HotpotQA paired experiment.",
    )
    subparsers = parser.add_subparsers(dest="phase", required=True)
    prediction = subparsers.add_parser("predict")
    prediction.add_argument("--request", required=True, type=Path)
    prediction.add_argument("--output-dir", required=True, type=Path)
    evaluation = subparsers.add_parser("evaluate")
    evaluation.add_argument("--execution-manifest", required=True, type=Path)
    evaluation.add_argument("--output-dir", required=True, type=Path)
    fixture = subparsers.add_parser("fixture-combined")
    fixture.add_argument("--request", required=True, type=Path)
    fixture.add_argument("--output-dir", required=True, type=Path)
    describe = subparsers.add_parser("describe")
    describe.add_argument("--request", required=True, type=Path)
    describe.add_argument("--variant", required=True, choices=("direct", "react"))
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.phase == "predict":
        outcome = run_hotpotqa_prediction_worker(
            request_path=args.request,
            output_dir=args.output_dir,
        )
    elif args.phase == "evaluate":
        outcome = run_hotpotqa_evaluation_worker(
            execution_manifest_path=args.execution_manifest,
            output_dir=args.output_dir,
        )
    elif args.phase == "fixture-combined":
        outcome = run_hotpotqa_worker(
            request_path=args.request,
            output_dir=args.output_dir,
        )
    else:
        experiment = load_hotpotqa_experiment_request(args.request)
        variant = experiment.payload["variants"][args.variant]
        print(
            json.dumps(
                {
                    "request_id": experiment.request_id,
                    "request_sha256": experiment.request_sha256,
                    "variant": args.variant,
                    "route_sha256": variant["route_sha256"],
                    "prompt_template_sha256": variant["prompt_template_sha256"],
                },
                sort_keys=True,
            )
        )
        return 0
    print(
        json.dumps(
            {
                "status": outcome.status,
                "exit_code": outcome.exit_code,
                "receipt_path": str(outcome.receipt_path),
            },
            sort_keys=True,
        )
    )
    return outcome.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
