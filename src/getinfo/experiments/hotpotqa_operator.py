from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping, Sequence, TextIO

from getinfo.experiments.hotpotqa_authority import (
    HotpotQAAuthority,
    load_production_hotpotqa_authority,
)
from getinfo.experiments.hotpotqa_external import (
    HotpotQAExternalProductionRuntime,
    approve_hotpotqa_external_request,
    compile_hotpotqa_external_request,
    execute_hotpotqa_external_evaluation_phase,
    execute_hotpotqa_external_prediction_phase,
    import_hotpotqa_external_execution,
)
from getinfo.experiments.hotpotqa_experiment import (
    HotpotQAModelRoute,
    compile_hotpotqa_experiment_request,
)
from getinfo.experiments.hotpotqa_isolation import (
    HotpotQAIsolationConfig,
    HotpotQAIsolationPaths,
    build_hotpotqa_isolation_policies,
)
from getinfo.experiments.hotpotqa_metrics import evaluator_identity
from getinfo.experiments.hotpotqa_production_layout import (
    load_hotpotqa_production_layout,
    stage_hotpotqa_production_layout,
    transfer_hotpotqa_prediction_for_evaluation,
)
from getinfo.experiments.models import canonical_sha256
from getinfo.experiments.serialization import (
    external_request_from_dict,
    external_request_to_dict,
    run_to_dict,
)


class HotpotQAOperatorBlocked(ValueError):
    """A durable operator transition could not be completed safely."""


@dataclass(frozen=True)
class OperatorDependencies:
    compile_experiment_request: Callable[..., object] = (
        compile_hotpotqa_experiment_request
    )
    compile_request: Callable[..., object] = compile_hotpotqa_external_request
    approve_request: Callable[..., object] = approve_hotpotqa_external_request
    execute_prediction_phase: Callable[..., object] = (
        execute_hotpotqa_external_prediction_phase
    )
    execute_evaluation_phase: Callable[..., object] = (
        execute_hotpotqa_external_evaluation_phase
    )
    import_execution: Callable[..., object] = import_hotpotqa_external_execution
    build_isolation_policies: Callable[..., object] = (
        build_hotpotqa_isolation_policies
    )
    stage_layout: Callable[..., object] = stage_hotpotqa_production_layout
    load_layout: Callable[..., object] = load_hotpotqa_production_layout
    transfer_prediction: Callable[..., object] = (
        transfer_hotpotqa_prediction_for_evaluation
    )
    load_authority: Callable[[Path], HotpotQAAuthority] = (
        load_production_hotpotqa_authority
    )
    request_to_dict: Callable[[object], dict[str, object]] = external_request_to_dict
    request_from_dict: Callable[[dict[str, object]], object] = external_request_from_dict
    run_to_dict: Callable[[object], dict[str, object]] = run_to_dict


DEFAULT_DEPENDENCIES = OperatorDependencies()
PRODUCTION_PROVIDER_GATEWAY_URL = "http://127.0.0.1:8081/v1"


def _json_bytes(payload: object) -> bytes:
    return (
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")


def _fsync_directory(path: Path) -> None:
    try:
        descriptor = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _write_immutable_json(path: Path, payload: object) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    content = _json_bytes(payload)
    if target.is_symlink():
        raise HotpotQAOperatorBlocked(
            f"operator state target is a symlink and cannot be trusted: {target.name}"
        )
    if target.exists():
        if not target.is_file() or target.read_bytes() != content:
            raise HotpotQAOperatorBlocked(
                f"operator state file already exists with different content: {target.name}"
            )
        return target

    descriptor, temporary_name = tempfile.mkstemp(
        dir=target.parent,
        prefix=f".{target.name}.",
        suffix=".tmp",
    )
    temporary = Path(temporary_name)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.link(temporary, target, follow_symlinks=False)
        except FileExistsError:
            if target.is_symlink() or not target.is_file() or target.read_bytes() != content:
                raise HotpotQAOperatorBlocked(
                    f"operator state file already exists with different content: {target.name}"
                )
        else:
            os.chmod(target, 0o600)
            _fsync_directory(target.parent)
    finally:
        temporary.unlink(missing_ok=True)
    return target


def _load_json_object(path: Path, *, label: str) -> dict[str, object]:
    source = Path(path)
    if source.is_symlink() or not source.is_file():
        raise HotpotQAOperatorBlocked(f"{label} is missing or unsafe: {source}")
    try:
        payload = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HotpotQAOperatorBlocked(f"{label} is not valid JSON: {source}") from exc
    if not isinstance(payload, dict):
        raise HotpotQAOperatorBlocked(f"{label} must contain one JSON object")
    return payload


def _approved_request(
    state_dir: Path,
    dependencies: OperatorDependencies,
) -> object:
    payload = _load_json_object(
        Path(state_dir) / "approved-request.json",
        label="approved request state",
    )
    return dependencies.request_from_dict(payload)


def _production_authority(
    args: argparse.Namespace,
    dependencies: OperatorDependencies,
) -> HotpotQAAuthority:
    return dependencies.load_authority(args.authority_home)


def _emit(stream: TextIO, payload: Mapping[str, object]) -> None:
    stream.write(json.dumps(dict(payload), ensure_ascii=False, sort_keys=True) + "\n")
    stream.flush()


def _phase_summary(phase: object, *, expected_phase: str) -> dict[str, object]:
    phase_name = getattr(phase, "phase", None)
    receipt_value = getattr(phase, "authority_receipt_path", None)
    receipt_path = Path(receipt_value) if isinstance(receipt_value, (str, Path)) else None
    if (
        phase_name != expected_phase
        or receipt_path is None
        or receipt_path.is_symlink()
        or not receipt_path.is_file()
    ):
        raise HotpotQAOperatorBlocked(
            f"{expected_phase} did not produce a trustworthy phase receipt"
        )
    return {
        "status": phase_name,
        "authority_receipt_path": str(receipt_path),
    }


def _compile(args: argparse.Namespace, dependencies: OperatorDependencies) -> Path:
    request = dependencies.compile_request(
        experiment_request_path=args.experiment_request,
        artifact_root=args.artifact_root,
        run_id=args.run_id,
        dossier_id=args.dossier_id,
        evidence_ids=tuple(args.evidence_ids),
        expires_in_seconds=args.expires_in_seconds,
    )
    return _write_immutable_json(
        args.state_dir / "compiled-request.json",
        dependencies.request_to_dict(request),
    )


def _compile_experiment(
    args: argparse.Namespace,
    dependencies: OperatorDependencies,
) -> object:
    identity = evaluator_identity(
        seed=args.bootstrap_seed,
        resample_count=args.bootstrap_resamples,
    )
    return dependencies.compile_experiment_request(
        benchmark_manifest_path=args.benchmark_manifest,
        output_path=args.output_path,
        contract_run_id=args.contract_run_id,
        topic_id=args.topic_id,
        hypothesis_id=args.hypothesis_id,
        hypothesis_statement=args.hypothesis_statement,
        evaluator_identity=identity.payload,
        route=HotpotQAModelRoute(),
        max_react_steps=5,
        search_top_k=3,
        max_cost_usd=0.0,
        max_model_calls=300,
        timeout_seconds=14_400,
        per_call_timeout_seconds=360,
        repository_root=args.repository_root,
        dependency_lock_path=args.dependency_lock,
    )


def _approve(args: argparse.Namespace, dependencies: OperatorDependencies) -> Path:
    compiled_payload = _load_json_object(
        args.state_dir / "compiled-request.json",
        label="compiled request state",
    )
    approval_payload = _load_json_object(
        args.approval_json,
        label="explicit approval",
    )
    approved = dependencies.approve_request(
        dependencies.request_from_dict(compiled_payload),
        approval_payload,
    )
    approved_payload = dependencies.request_to_dict(approved)
    normalized_approved = json.loads(_json_bytes(approved_payload))
    normalized_approval = json.loads(_json_bytes(approval_payload))
    if (
        normalized_approved.get("status") != "approved_unexecuted"
        or normalized_approved.get("approval") != normalized_approval
    ):
        raise HotpotQAOperatorBlocked(
            "approved request does not preserve the explicit approval JSON"
        )
    return _write_immutable_json(
        args.state_dir / "approved-request.json",
        approved_payload,
    )


def _production_runtime(args: argparse.Namespace) -> HotpotQAExternalProductionRuntime:
    return HotpotQAExternalProductionRuntime(
        isolation_config=HotpotQAIsolationConfig(
            provider_gateway_url=PRODUCTION_PROVIDER_GATEWAY_URL,
            worker_pythonpath=tuple(args.worker_pythonpath),
        ),
        isolation_paths=HotpotQAIsolationPaths(
            evaluator_gold_path=args.evaluator_private_gold,
            prediction_output_dir=args.prediction_root,
            evaluation_output_dir=args.evaluation_root,
            secret_paths=tuple(args.secret_paths),
            prediction_inputs=tuple(args.prediction_inputs),
            evaluation_inputs=tuple(args.evaluation_inputs),
        ),
        provider_event_artifact_path=args.provider_event_artifact,
    )


def _stage_layout(
    args: argparse.Namespace,
    dependencies: OperatorDependencies,
) -> object:
    policies = dependencies.build_isolation_policies(
        HotpotQAIsolationConfig(
            provider_gateway_url=PRODUCTION_PROVIDER_GATEWAY_URL,
            worker_pythonpath=tuple(args.worker_pythonpath),
        )
    )
    return dependencies.stage_layout(
        source_root=args.source_root,
        run_root=args.run_root,
        prediction_uid=policies.prediction.uid,
        prediction_gid=policies.prediction.gid,
        evaluation_uid=policies.evaluation.uid,
        evaluation_gid=policies.evaluation.gid,
    )


def _transfer_prediction(
    args: argparse.Namespace,
    dependencies: OperatorDependencies,
) -> object:
    approved = _approved_request(args.state_dir, dependencies)
    layout = dependencies.load_layout(args.run_root)
    return dependencies.transfer_prediction(
        layout=layout,
        authority=_production_authority(args, dependencies),
        request_id=approved.request_id,
        request_sha256=canonical_sha256(dependencies.request_to_dict(approved)),
        job_bundle_sha256=approved.job_bundle.content_sha256,
        evaluation_uid=layout.evaluation_uid,
        evaluation_gid=layout.evaluation_gid,
    )


def _predict(
    args: argparse.Namespace,
    dependencies: OperatorDependencies,
) -> object:
    return dependencies.execute_prediction_phase(
        approved_request=_approved_request(args.state_dir, dependencies),
        dataset_dir=args.dataset_dir,
        bundle_root=args.bundle_root,
        authority=_production_authority(args, dependencies),
        production_runtime=_production_runtime(args),
    )


def _evaluate(
    args: argparse.Namespace,
    dependencies: OperatorDependencies,
) -> object:
    return dependencies.execute_evaluation_phase(
        approved_request=_approved_request(args.state_dir, dependencies),
        dataset_dir=args.dataset_dir,
        bundle_root=args.bundle_root,
        evaluator_gold_path=args.evaluator_private_gold,
        authority=_production_authority(args, dependencies),
        production_runtime=_production_runtime(args),
    )


def _import(
    args: argparse.Namespace,
    dependencies: OperatorDependencies,
) -> Path:
    run = dependencies.import_execution(
        approved_request=_approved_request(args.state_dir, dependencies),
        execution_manifest_path=args.execution_manifest,
        evaluation_result_path=args.evaluation_result,
        started_at=args.started_at,
        finished_at=args.finished_at,
        authority=_production_authority(args, dependencies),
        provider_event_artifact_path=args.provider_event_artifact,
    )
    return _write_immutable_json(
        args.state_dir / "imported-run.json",
        dependencies.run_to_dict(run),
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Operate a durable, approval-gated HotpotQA external experiment.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    compile_experiment_parser = subparsers.add_parser("compile-experiment")
    compile_experiment_parser.add_argument(
        "--benchmark-manifest",
        required=True,
        type=Path,
    )
    compile_experiment_parser.add_argument("--output-path", required=True, type=Path)
    compile_experiment_parser.add_argument("--contract-run-id", required=True)
    compile_experiment_parser.add_argument("--topic-id", required=True)
    compile_experiment_parser.add_argument("--hypothesis-id", required=True)
    compile_experiment_parser.add_argument("--hypothesis-statement", required=True)
    compile_experiment_parser.add_argument(
        "--repository-root",
        required=True,
        type=Path,
    )
    compile_experiment_parser.add_argument(
        "--dependency-lock",
        required=True,
        type=Path,
    )
    compile_experiment_parser.add_argument(
        "--bootstrap-seed",
        type=int,
        default=20260824,
    )
    compile_experiment_parser.add_argument(
        "--bootstrap-resamples",
        type=int,
        default=10_000,
    )

    compile_parser = subparsers.add_parser("compile")
    compile_parser.add_argument("--state-dir", required=True, type=Path)
    compile_parser.add_argument("--experiment-request", required=True, type=Path)
    compile_parser.add_argument("--artifact-root", required=True, type=Path)
    compile_parser.add_argument("--run-id", required=True)
    compile_parser.add_argument("--dossier-id", required=True)
    compile_parser.add_argument(
        "--evidence-id",
        dest="evidence_ids",
        required=True,
        action="append",
    )
    compile_parser.add_argument("--expires-in-seconds", type=int, default=3_600)

    approve_parser = subparsers.add_parser("approve")
    approve_parser.add_argument("--state-dir", required=True, type=Path)
    approve_parser.add_argument("--approval-json", required=True, type=Path)

    stage_parser = subparsers.add_parser("stage")
    stage_parser.add_argument("--source-root", required=True, type=Path)
    stage_parser.add_argument("--run-root", required=True, type=Path)
    stage_parser.add_argument(
        "--worker-pythonpath",
        required=True,
        action="append",
        type=Path,
    )

    transfer_parser = subparsers.add_parser("transfer")
    transfer_parser.add_argument("--state-dir", required=True, type=Path)
    transfer_parser.add_argument("--authority-home", required=True, type=Path)
    transfer_parser.add_argument("--run-root", required=True, type=Path)

    def add_production_runtime_arguments(
        phase_parser: argparse.ArgumentParser,
    ) -> None:
        phase_parser.add_argument("--authority-home", required=True, type=Path)
        phase_parser.add_argument("--prediction-root", required=True, type=Path)
        phase_parser.add_argument("--evaluation-root", required=True, type=Path)
        phase_parser.add_argument(
            "--evaluator-private-gold",
            required=True,
            type=Path,
        )
        phase_parser.add_argument(
            "--provider-event-artifact",
            required=True,
            type=Path,
        )
        phase_parser.add_argument(
            "--secret-path",
            dest="secret_paths",
            required=True,
            action="append",
            type=Path,
        )
        phase_parser.add_argument(
            "--prediction-input",
            dest="prediction_inputs",
            required=True,
            action="append",
            type=Path,
        )
        phase_parser.add_argument(
            "--evaluation-input",
            dest="evaluation_inputs",
            required=True,
            action="append",
            type=Path,
        )
        phase_parser.add_argument(
            "--worker-pythonpath",
            required=True,
            action="append",
            type=Path,
        )

    predict_parser = subparsers.add_parser("predict")
    predict_parser.add_argument("--state-dir", required=True, type=Path)
    predict_parser.add_argument("--dataset-dir", required=True, type=Path)
    predict_parser.add_argument("--bundle-root", required=True, type=Path)
    add_production_runtime_arguments(predict_parser)

    evaluate_parser = subparsers.add_parser("evaluate")
    evaluate_parser.add_argument("--state-dir", required=True, type=Path)
    evaluate_parser.add_argument("--dataset-dir", required=True, type=Path)
    evaluate_parser.add_argument("--bundle-root", required=True, type=Path)
    add_production_runtime_arguments(evaluate_parser)

    import_parser = subparsers.add_parser("import")
    import_parser.add_argument("--state-dir", required=True, type=Path)
    import_parser.add_argument("--authority-home", required=True, type=Path)
    import_parser.add_argument("--execution-manifest", required=True, type=Path)
    import_parser.add_argument("--evaluation-result", required=True, type=Path)
    import_parser.add_argument("--started-at", required=True)
    import_parser.add_argument("--finished-at", required=True)
    import_parser.add_argument(
        "--provider-event-artifact",
        required=True,
        type=Path,
    )
    return parser


def _redacted_error(error: Exception, environ: Mapping[str, str]) -> str:
    message = str(error)
    for name, value in environ.items():
        normalized = name.upper()
        if value and any(
            marker in normalized
            for marker in ("API_KEY", "ACCESS_TOKEN", "PASSWORD", "SECRET", "CREDENTIAL")
        ):
            message = message.replace(value, "<redacted>")
    return f"{type(error).__name__}: {message}"


def main(
    argv: Sequence[str] | None = None,
    *,
    dependencies: OperatorDependencies = DEFAULT_DEPENDENCIES,
    environ: Mapping[str, str] | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> int:
    args = build_parser().parse_args(list(argv) if argv is not None else None)
    environment = os.environ if environ is None else environ
    output = sys.stdout if stdout is None else stdout
    errors = sys.stderr if stderr is None else stderr
    try:
        if args.command == "compile-experiment":
            request = _compile_experiment(args, dependencies)
            request_path = Path(request.request_path)
            if request_path.is_symlink() or not request_path.is_file():
                raise HotpotQAOperatorBlocked(
                    "experiment compiler did not produce a trustworthy request"
                )
            _emit(
                output,
                {
                    "status": "experiment_frozen",
                    "request_id": request.request_id,
                    "request_path": str(request_path),
                },
            )
        elif args.command == "compile":
            path = _compile(args, dependencies)
            _emit(output, {"status": "compiled", "state_path": str(path)})
        elif args.command == "approve":
            path = _approve(args, dependencies)
            _emit(output, {"status": "approved_unexecuted", "state_path": str(path)})
        elif args.command == "stage":
            layout = _stage_layout(args, dependencies)
            receipt = Path(layout.layout_receipt_path)
            if receipt.is_symlink() or not receipt.is_file():
                raise HotpotQAOperatorBlocked(
                    "production layout did not produce a trustworthy receipt"
                )
            _emit(output, {"status": "staged", "layout_receipt_path": str(receipt)})
        elif args.command == "transfer":
            transfer = _transfer_prediction(args, dependencies)
            receipt = Path(transfer.transfer_receipt_path)
            if receipt.is_symlink() or not receipt.is_file():
                raise HotpotQAOperatorBlocked(
                    "prediction transfer did not produce a trustworthy receipt"
                )
            _emit(
                output,
                {"status": "transferred", "transfer_receipt_path": str(receipt)},
            )
        elif args.command == "predict":
            phase = _predict(args, dependencies)
            _emit(
                output,
                _phase_summary(phase, expected_phase="prediction_without_gold"),
            )
        elif args.command == "evaluate":
            phase = _evaluate(args, dependencies)
            _emit(
                output,
                _phase_summary(
                    phase,
                    expected_phase="evaluation_without_model_provider",
                ),
            )
        else:
            path = _import(args, dependencies)
            _emit(output, {"status": "imported", "state_path": str(path)})
    except Exception as exc:
        errors.write(_redacted_error(exc, environment) + "\n")
        errors.flush()
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
