from __future__ import annotations

import argparse
import io
import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from getinfo.experiments.hotpotqa_external import HotpotQAExternalProductionRuntime
from getinfo.experiments.hotpotqa_isolation import (
    HotpotQAIsolationConfig,
    HotpotQAIsolationPaths,
)
from getinfo.experiments.hotpotqa_operator import (
    OperatorDependencies,
    build_parser,
    main,
)


def _request_to_dict(value: object) -> dict[str, object]:
    assert isinstance(value, dict)
    return dict(value)


def _request_from_dict(value: dict[str, object]) -> dict[str, object]:
    return dict(value)


def _unexpected(*args: object, **kwargs: object) -> object:
    raise AssertionError("unexpected dependency call")


BASE_DEPENDENCIES = OperatorDependencies(
    compile_experiment_request=_unexpected,
    compile_request=_unexpected,
    approve_request=_unexpected,
    execute_prediction_phase=_unexpected,
    execute_evaluation_phase=_unexpected,
    import_execution=_unexpected,
    request_to_dict=_request_to_dict,
    request_from_dict=_request_from_dict,
    run_to_dict=_request_to_dict,
)


def _runtime_argv(tmp_path: Path) -> list[str]:
    return [
        "--authority-home",
        str(tmp_path / "authority-home"),
        "--prediction-root",
        str(tmp_path / "prediction"),
        "--evaluation-root",
        str(tmp_path / "evaluation"),
        "--evaluator-private-gold",
        str(tmp_path / "private" / "gold.jsonl"),
        "--provider-event-artifact",
        str(tmp_path / "authority" / "provider-events.json"),
        "--secret-path",
        str(tmp_path / "secrets" / "cpa.env"),
        "--prediction-input",
        str(tmp_path / "inputs" / "prediction.json"),
        "--evaluation-input",
        str(tmp_path / "inputs" / "evaluation.json"),
        "--worker-pythonpath",
        str(tmp_path / "code" / "src"),
        "--worker-pythonpath",
        str(tmp_path / "venv" / "site-packages"),
    ]


def _compile_argv(state_dir: Path) -> list[str]:
    return [
        "compile",
        "--state-dir",
        str(state_dir),
        "--experiment-request",
        str(state_dir / "experiment" / "request.json"),
        "--artifact-root",
        str(state_dir / "artifacts"),
        "--run-id",
        "run-live-1",
        "--dossier-id",
        "dossier-shunyu-agent-systems",
        "--evidence-id",
        "evidence-react-paper",
        "--evidence-id",
        "evidence-hotpotqa-paper",
    ]


def test_production_compile_separates_worker_and_gateway_timeouts(
    tmp_path: Path,
) -> None:
    calls: list[dict[str, object]] = []

    def compile_experiment_request(**kwargs: object) -> object:
        calls.append(dict(kwargs))
        return SimpleNamespace(request_path=tmp_path / "request.json")

    dependencies = replace(
        BASE_DEPENDENCIES,
        compile_experiment_request=compile_experiment_request,
    )
    parser = build_parser()
    args = parser.parse_args(
        [
            "compile-experiment",
            "--benchmark-manifest",
            str(tmp_path / "benchmark.json"),
            "--output-path",
            str(tmp_path / "request.json"),
            "--contract-run-id",
            "run-live-1",
            "--topic-id",
            "topic-agent-systems",
            "--hypothesis-id",
            "hypothesis-react",
            "--hypothesis-statement",
            "ReAct improves paired answer quality.",
            "--repository-root",
            str(tmp_path / "repo"),
            "--dependency-lock",
            str(tmp_path / "requirements.lock"),
        ]
    )

    from getinfo.experiments import hotpotqa_operator as operator_module

    operator_module._compile_experiment(args, dependencies)

    assert calls[0]["max_model_calls"] == 300
    assert calls[0]["per_call_timeout_seconds"] == 360


@pytest.mark.parametrize(
    ("argv", "command", "expected"),
    [
        (
            [
                "compile",
                "--state-dir",
                "/state",
                "--experiment-request",
                "/data/request.json",
                "--artifact-root",
                "/artifacts",
                "--run-id",
                "run-1",
                "--dossier-id",
                "dossier-1",
                "--evidence-id",
                "evidence-1",
            ],
            "compile",
            {"run_id": "run-1", "evidence_ids": ["evidence-1"]},
        ),
        (
            [
                "approve",
                "--state-dir",
                "/state",
                "--approval-json",
                "/private/approval.json",
            ],
            "approve",
            {"approval_json": Path("/private/approval.json")},
        ),
        (
            [
                "predict",
                "--state-dir",
                "/state",
                "--authority-home",
                "/authority-home",
                "--dataset-dir",
                "/capsule",
                "--bundle-root",
                "/run",
                "--prediction-root",
                "/run",
                "--evaluation-root",
                "/evaluation",
                "--evaluator-private-gold",
                "/private/gold.jsonl",
                "--provider-event-artifact",
                "/authority/provider-events.json",
                "--secret-path",
                "/private/cpa.env",
                "--prediction-input",
                "/capsule/prediction.json",
                "--evaluation-input",
                "/capsule/evaluation.json",
                "--worker-pythonpath",
                "/code/src",
            ],
            "predict",
            {
                "dataset_dir": Path("/capsule"),
                "bundle_root": Path("/run"),
                "prediction_root": Path("/run"),
                "evaluation_root": Path("/evaluation"),
                "provider_event_artifact": Path(
                    "/authority/provider-events.json"
                ),
                "authority_home": Path("/authority-home"),
            },
        ),
        (
            [
                "evaluate",
                "--state-dir",
                "/state",
                "--authority-home",
                "/authority-home",
                "--dataset-dir",
                "/capsule",
                "--bundle-root",
                "/run",
                "--prediction-root",
                "/prediction",
                "--evaluation-root",
                "/run",
                "--evaluator-private-gold",
                "/private/gold.jsonl",
                "--provider-event-artifact",
                "/authority/provider-events.json",
                "--secret-path",
                "/private/cpa.env",
                "--prediction-input",
                "/capsule/prediction.json",
                "--evaluation-input",
                "/capsule/evaluation.json",
                "--worker-pythonpath",
                "/code/src",
            ],
            "evaluate",
            {
                "evaluator_private_gold": Path("/private/gold.jsonl"),
                "prediction_root": Path("/prediction"),
                "evaluation_root": Path("/run"),
                "authority_home": Path("/authority-home"),
            },
        ),
        (
            [
                "import",
                "--state-dir",
                "/state",
                "--authority-home",
                "/authority-home",
                "--execution-manifest",
                "/run/execution/manifest.json",
                "--evaluation-result",
                "/run/evaluation/result.json",
                "--started-at",
                "2026-08-24T01:00:00+00:00",
                "--finished-at",
                "2026-08-24T01:10:00+00:00",
                "--provider-event-artifact",
                "/authority/provider-events.json",
            ],
            "import",
            {
                "finished_at": "2026-08-24T01:10:00+00:00",
                "provider_event_artifact": Path(
                    "/authority/provider-events.json"
                ),
                "authority_home": Path("/authority-home"),
            },
        ),
    ],
)
def test_parser_exposes_all_operator_commands(
    argv: list[str],
    command: str,
    expected: dict[str, object],
) -> None:
    args = build_parser().parse_args(argv)

    assert args.command == command
    for field, value in expected.items():
        assert getattr(args, field) == value


def test_compile_parser_registers_run_id_exactly_once() -> None:
    parser = build_parser()
    subparsers = next(
        action
        for action in parser._actions
        if isinstance(action, argparse._SubParsersAction)
    )
    compile_parser = subparsers.choices["compile"]

    assert sum(
        action.option_strings.count("--run-id")
        for action in compile_parser._actions
    ) == 1


def test_compile_experiment_freezes_model_evaluator_and_environment(
    tmp_path: Path,
) -> None:
    output_path = tmp_path / "source" / "experiment" / "request.json"
    calls: list[dict[str, object]] = []

    def compile_experiment(**kwargs: object):
        calls.append(kwargs)
        output_path.parent.mkdir(parents=True)
        output_path.write_text("{}\n", encoding="utf-8")
        return SimpleNamespace(
            request_path=output_path,
            request_id="hotpotqa-request-frozen",
        )

    stdout = io.StringIO()
    exit_code = main(
        [
            "compile-experiment",
            "--benchmark-manifest",
            str(tmp_path / "source" / "benchmark" / "manifest.json"),
            "--output-path",
            str(output_path),
            "--contract-run-id",
            "agent-systems-live-1",
            "--topic-id",
            "topic-agent-systems",
            "--hypothesis-id",
            "hypothesis-react-loop",
            "--hypothesis-statement",
            "A bounded ReAct loop improves paired HotpotQA outcomes.",
            "--repository-root",
            str(tmp_path / "code"),
            "--dependency-lock",
            str(tmp_path / "code" / "requirements-production.lock"),
        ],
        dependencies=replace(
            BASE_DEPENDENCIES,
            compile_experiment_request=compile_experiment,
        ),
        environ={},
        stdout=stdout,
        stderr=io.StringIO(),
    )

    assert exit_code == 0
    assert calls[0]["max_react_steps"] == 5
    assert calls[0]["search_top_k"] == 3
    assert calls[0]["max_model_calls"] == 300
    assert calls[0]["timeout_seconds"] == 14_400
    assert calls[0]["max_cost_usd"] == 0.0
    assert calls[0]["route"].model == "gpt-5.6-sol"
    assert calls[0]["route"].reasoning_effort == "xhigh"
    assert calls[0]["evaluator_identity"]["bootstrap"]["resamples"] == 10_000
    assert json.loads(stdout.getvalue())["request_id"] == "hotpotqa-request-frozen"


def test_import_requires_provider_event_artifact() -> None:
    with pytest.raises(SystemExit):
        build_parser().parse_args(
            [
                "import",
                "--state-dir",
                "/state",
                "--execution-manifest",
                "/run/execution/manifest.json",
                "--evaluation-result",
                "/run/evaluation/result.json",
                "--started-at",
                "2026-08-24T01:00:00+00:00",
                "--finished-at",
                "2026-08-24T01:10:00+00:00",
            ]
        )


def test_stage_and_transfer_delegate_to_governed_layout_services(
    tmp_path: Path,
) -> None:
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    approved_payload = {"request_id": "external-request-1", "status": "approved_unexecuted"}
    (state_dir / "approved-request.json").write_text(
        json.dumps(approved_payload),
        encoding="utf-8",
    )
    job_bundle = SimpleNamespace(content_sha256="b" * 64)
    approved = SimpleNamespace(request_id="external-request-1", job_bundle=job_bundle)
    policies = SimpleNamespace(
        prediction=SimpleNamespace(uid=2201, gid=2201),
        evaluation=SimpleNamespace(uid=2202, gid=2202),
    )
    layout = SimpleNamespace(
        layout_receipt_path=tmp_path / "run" / "authority" / "layout.json",
        transfer_receipt_path=tmp_path
        / "run"
        / "authority"
        / "prediction-transfer.json",
        evaluation_uid=2202,
        evaluation_gid=2202,
    )
    layout.layout_receipt_path.parent.mkdir(parents=True)
    layout.layout_receipt_path.write_text("{}\n", encoding="utf-8")
    calls: list[tuple[str, dict[str, object]]] = []

    def stage(**kwargs: object):
        calls.append(("stage", kwargs))
        return layout

    def transfer(**kwargs: object):
        calls.append(("transfer", kwargs))
        layout.transfer_receipt_path.write_text("{}\n", encoding="utf-8")
        return SimpleNamespace(transfer_receipt_path=layout.transfer_receipt_path)

    dependencies = replace(
        BASE_DEPENDENCIES,
        request_from_dict=lambda _payload: approved,
        request_to_dict=lambda _request: approved_payload,
        build_isolation_policies=lambda _config: policies,
        stage_layout=stage,
        load_layout=lambda _root: layout,
        transfer_prediction=transfer,
        load_authority=lambda home: ("authority", home),
    )
    worker_path = tmp_path / "code" / "src"

    assert main(
        [
            "stage",
            "--source-root",
            str(tmp_path / "source"),
            "--run-root",
            str(tmp_path / "run"),
            "--worker-pythonpath",
            str(worker_path),
        ],
        dependencies=dependencies,
        environ={},
        stdout=io.StringIO(),
        stderr=io.StringIO(),
    ) == 0
    assert main(
        [
            "transfer",
            "--state-dir",
            str(state_dir),
            "--authority-home",
            str(tmp_path / "authority-home"),
            "--run-root",
            str(tmp_path / "run"),
        ],
        dependencies=dependencies,
        environ={},
        stdout=io.StringIO(),
        stderr=io.StringIO(),
    ) == 0

    assert calls[0] == (
        "stage",
        {
            "source_root": tmp_path / "source",
            "run_root": tmp_path / "run",
            "prediction_uid": 2201,
            "prediction_gid": 2201,
            "evaluation_uid": 2202,
            "evaluation_gid": 2202,
        },
    )
    assert calls[1][0] == "transfer"
    assert calls[1][1]["layout"] is layout
    assert calls[1][1]["authority"] == (
        "authority",
        tmp_path / "authority-home",
    )
    assert calls[1][1]["request_id"] == "external-request-1"
    assert calls[1][1]["job_bundle_sha256"] == "b" * 64
    assert len(str(calls[1][1]["request_sha256"])) == 64


def test_compile_and_explicit_approval_round_trip_through_state_files(
    tmp_path: Path,
) -> None:
    state_dir = tmp_path / "operator-state"
    compiled = {
        "request_id": "request-1",
        "status": "blocked_pending_approval",
    }
    approval = {
        "approval_id": "approval-human-1",
        "adapter_name": "hotpotqa",
        "approved_by": "human-reviewer",
        "approved_at": "2026-08-24T01:00:00+00:00",
        "expires_at": "2026-08-25T01:00:00+00:00",
        "maximum_cost_usd": 2.0,
        "allowed_data_sha256": ["a" * 64],
    }
    approval_path = tmp_path / "private-approval.json"
    approval_path.write_text(json.dumps(approval), encoding="utf-8")
    seen_compile: list[dict[str, object]] = []
    seen_approval: list[dict[str, object]] = []

    def compile_request(**kwargs: object) -> dict[str, object]:
        seen_compile.append(kwargs)
        return compiled

    def approve_request(
        request: dict[str, object],
        metadata: dict[str, object],
    ) -> dict[str, object]:
        assert request == compiled
        seen_approval.append(dict(metadata))
        return {**request, "status": "approved_unexecuted", "approval": metadata}

    dependencies = replace(
        BASE_DEPENDENCIES,
        compile_request=compile_request,
        approve_request=approve_request,
    )
    compile_stdout = io.StringIO()
    approve_stdout = io.StringIO()

    assert main(
        _compile_argv(state_dir),
        dependencies=dependencies,
        environ={},
        stdout=compile_stdout,
        stderr=io.StringIO(),
    ) == 0
    assert main(
        [
            "approve",
            "--state-dir",
            str(state_dir),
            "--approval-json",
            str(approval_path),
        ],
        dependencies=dependencies,
        environ={},
        stdout=approve_stdout,
        stderr=io.StringIO(),
    ) == 0

    assert json.loads((state_dir / "compiled-request.json").read_text()) == compiled
    approved_payload = json.loads((state_dir / "approved-request.json").read_text())
    assert approved_payload["status"] == "approved_unexecuted"
    assert approved_payload["approval"] == approval
    assert seen_compile == [
        {
            "experiment_request_path": state_dir / "experiment" / "request.json",
            "artifact_root": state_dir / "artifacts",
            "run_id": "run-live-1",
            "dossier_id": "dossier-shunyu-agent-systems",
            "evidence_ids": (
                "evidence-react-paper",
                "evidence-hotpotqa-paper",
            ),
            "expires_in_seconds": 3_600,
        }
    ]
    assert seen_approval == [approval]


def test_approve_refuses_output_that_changes_explicit_approval(
    tmp_path: Path,
) -> None:
    state_dir = tmp_path / "operator-state"
    state_dir.mkdir()
    compiled = {"request_id": "request-1", "status": "blocked_pending_approval"}
    (state_dir / "compiled-request.json").write_text(
        json.dumps(compiled),
        encoding="utf-8",
    )
    approval = {
        "approval_id": "approval-human-1",
        "adapter_name": "hotpotqa",
        "approved_by": "human-reviewer",
        "approved_at": "2026-08-24T01:00:00+00:00",
        "expires_at": "2026-08-25T01:00:00+00:00",
        "maximum_cost_usd": 2.0,
        "allowed_data_sha256": ["a" * 64],
    }
    approval_path = tmp_path / "approval.json"
    approval_path.write_text(json.dumps(approval), encoding="utf-8")
    dependencies = replace(
        BASE_DEPENDENCIES,
        approve_request=lambda request, metadata: {
            **request,
            "status": "approved_unexecuted",
            "approval": {**metadata, "approved_by": "substituted-reviewer"},
        },
    )
    stderr = io.StringIO()

    exit_code = main(
        [
            "approve",
            "--state-dir",
            str(state_dir),
            "--approval-json",
            str(approval_path),
        ],
        dependencies=dependencies,
        environ={},
        stdout=io.StringIO(),
        stderr=stderr,
    )

    assert exit_code == 1
    assert "explicit approval" in stderr.getvalue()
    assert not (state_dir / "approved-request.json").exists()


def test_state_file_is_idempotent_but_never_overwrites_different_content(
    tmp_path: Path,
) -> None:
    state_dir = tmp_path / "operator-state"
    current = {"request_id": "request-1", "status": "blocked_pending_approval"}
    dependencies = replace(
        BASE_DEPENDENCIES,
        compile_request=lambda **kwargs: current,
    )

    assert main(
        _compile_argv(state_dir),
        dependencies=dependencies,
        environ={},
        stdout=io.StringIO(),
        stderr=io.StringIO(),
    ) == 0
    assert main(
        _compile_argv(state_dir),
        dependencies=dependencies,
        environ={},
        stdout=io.StringIO(),
        stderr=io.StringIO(),
    ) == 0

    conflicting = replace(
        dependencies,
        compile_request=lambda **kwargs: {
            "request_id": "request-2",
            "status": "blocked_pending_approval",
        },
    )
    stderr = io.StringIO()
    assert main(
        _compile_argv(state_dir),
        dependencies=conflicting,
        environ={},
        stdout=io.StringIO(),
        stderr=stderr,
    ) == 1
    assert "different content" in stderr.getvalue()
    assert json.loads((state_dir / "compiled-request.json").read_text()) == current


@pytest.mark.parametrize("command", ["predict", "evaluate", "import"])
def test_governed_commands_require_fixed_production_authority(
    tmp_path: Path,
    command: str,
) -> None:
    state_dir = tmp_path / "operator-state"
    state_dir.mkdir()
    (state_dir / "approved-request.json").write_text(
        json.dumps({"request_id": "request-1", "status": "approved_unexecuted"}),
        encoding="utf-8",
    )
    stderr = io.StringIO()
    command_args = [command, "--state-dir", str(state_dir)]
    if command in {"predict", "evaluate"}:
        command_args.extend(
            [
                "--dataset-dir",
                str(tmp_path / "capsule"),
                "--bundle-root",
                str(tmp_path / command),
            ]
        )
        command_args.extend(_runtime_argv(tmp_path))
    if command == "import":
        command_args.extend(
            [
                "--execution-manifest",
                str(tmp_path / "run" / "execution" / "manifest.json"),
                "--evaluation-result",
                str(tmp_path / "run" / "evaluation" / "result.json"),
                "--started-at",
                "2026-08-24T01:00:00+00:00",
                "--finished-at",
                "2026-08-24T01:10:00+00:00",
                "--provider-event-artifact",
                str(tmp_path / "authority" / "provider-events.json"),
            ]
        )

    if command == "import":
        command_args.extend(
            ["--authority-home", str(tmp_path / "authority-home")]
        )

    def unavailable_authority(_home: Path) -> object:
        raise ValueError("root-owned production authority is unavailable")

    exit_code = main(
        command_args,
        dependencies=replace(
            BASE_DEPENDENCIES,
            load_authority=unavailable_authority,
        ),
        environ={},
        stdout=io.StringIO(),
        stderr=stderr,
    )

    assert exit_code == 1
    assert "root-owned production authority" in stderr.getvalue()
    assert "GETINFO_HARNESS_INTEGRITY_KEY" not in stderr.getvalue()


def test_predict_evaluate_and_import_delegate_with_governed_inputs(
    tmp_path: Path,
) -> None:
    state_dir = tmp_path / "operator-state"
    state_dir.mkdir()
    approved = {"request_id": "request-1", "status": "approved_unexecuted"}
    (state_dir / "approved-request.json").write_text(
        json.dumps(approved),
        encoding="utf-8",
    )
    authority = object()
    calls: list[tuple[str, dict[str, object]]] = []

    def prediction(**kwargs: object) -> SimpleNamespace:
        calls.append(("predict", kwargs))
        receipt_path = tmp_path / "prediction-authority.json"
        receipt_path.write_text("{}\n", encoding="utf-8")
        return SimpleNamespace(
            phase="prediction_without_gold",
            authority_receipt_path=receipt_path,
        )

    def evaluation(**kwargs: object) -> SimpleNamespace:
        calls.append(("evaluate", kwargs))
        receipt_path = tmp_path / "evaluation-authority.json"
        receipt_path.write_text("{}\n", encoding="utf-8")
        return SimpleNamespace(
            phase="evaluation_without_model_provider",
            authority_receipt_path=receipt_path,
        )

    def import_execution(**kwargs: object) -> dict[str, object]:
        calls.append(("import", kwargs))
        return {"run_id": "operator-test-run", "status": "operator-test-only"}

    dependencies = replace(
        BASE_DEPENDENCIES,
        execute_prediction_phase=prediction,
        execute_evaluation_phase=evaluation,
        import_execution=import_execution,
        load_authority=lambda _home: authority,
    )
    shared = {
        "dependencies": dependencies,
        "environ": {},
        "stdout": io.StringIO(),
        "stderr": io.StringIO(),
    }
    dataset_dir = tmp_path / "capsule"
    prediction_root = tmp_path / "prediction"
    evaluation_root = tmp_path / "evaluation"
    private_gold = tmp_path / "private" / "gold.jsonl"
    provider_events = tmp_path / "authority" / "provider-events.json"
    secret_path = tmp_path / "secrets" / "cpa.env"
    prediction_input = tmp_path / "inputs" / "prediction.json"
    evaluation_input = tmp_path / "inputs" / "evaluation.json"
    expected_runtime = HotpotQAExternalProductionRuntime(
        isolation_config=HotpotQAIsolationConfig(
            provider_gateway_url="http://127.0.0.1:8081/v1",
            worker_pythonpath=(
                tmp_path / "code" / "src",
                tmp_path / "venv" / "site-packages",
            ),
        ),
        isolation_paths=HotpotQAIsolationPaths(
            evaluator_gold_path=private_gold,
            prediction_output_dir=prediction_root,
            evaluation_output_dir=evaluation_root,
            secret_paths=(secret_path,),
            prediction_inputs=(prediction_input,),
            evaluation_inputs=(evaluation_input,),
        ),
        provider_event_artifact_path=provider_events,
    )

    assert main(
        [
            "predict",
            "--state-dir",
            str(state_dir),
            "--dataset-dir",
            str(dataset_dir),
            "--bundle-root",
            str(prediction_root),
            *_runtime_argv(tmp_path),
        ],
        **shared,
    ) == 0
    assert main(
        [
            "evaluate",
            "--state-dir",
            str(state_dir),
            "--dataset-dir",
            str(dataset_dir),
            "--bundle-root",
            str(evaluation_root),
            *_runtime_argv(tmp_path),
        ],
        **shared,
    ) == 0
    assert main(
        [
            "import",
            "--state-dir",
            str(state_dir),
            "--authority-home",
            str(tmp_path / "authority-home"),
            "--execution-manifest",
            str(evaluation_root / "execution" / "manifest.json"),
            "--evaluation-result",
            str(evaluation_root / "evaluation" / "result.json"),
            "--started-at",
            "2026-08-24T01:00:00+00:00",
            "--finished-at",
            "2026-08-24T01:10:00+00:00",
            "--provider-event-artifact",
            str(provider_events),
        ],
        **shared,
    ) == 0

    assert [name for name, _ in calls] == ["predict", "evaluate", "import"]
    assert calls[0][1] == {
        "approved_request": approved,
        "dataset_dir": dataset_dir,
        "bundle_root": prediction_root,
        "authority": authority,
        "production_runtime": expected_runtime,
    }
    assert calls[1][1] == {
        "approved_request": approved,
        "dataset_dir": dataset_dir,
        "bundle_root": evaluation_root,
        "evaluator_gold_path": private_gold,
        "authority": authority,
        "production_runtime": expected_runtime,
    }
    assert calls[2][1] == {
        "approved_request": approved,
        "execution_manifest_path": evaluation_root / "execution" / "manifest.json",
        "evaluation_result_path": evaluation_root / "evaluation" / "result.json",
        "started_at": "2026-08-24T01:00:00+00:00",
        "finished_at": "2026-08-24T01:10:00+00:00",
        "authority": authority,
        "provider_event_artifact_path": provider_events,
    }
    assert json.loads((state_dir / "imported-run.json").read_text()) == {
        "run_id": "operator-test-run",
        "status": "operator-test-only",
    }


def test_predict_refuses_to_report_success_without_a_phase_receipt(
    tmp_path: Path,
) -> None:
    state_dir = tmp_path / "operator-state"
    state_dir.mkdir()
    (state_dir / "approved-request.json").write_text(
        json.dumps({"request_id": "request-1", "status": "approved_unexecuted"}),
        encoding="utf-8",
    )
    stdout = io.StringIO()
    stderr = io.StringIO()

    exit_code = main(
        [
            "predict",
            "--state-dir",
            str(state_dir),
            "--dataset-dir",
            str(tmp_path / "capsule"),
            "--bundle-root",
            str(tmp_path / "prediction"),
            *_runtime_argv(tmp_path),
        ],
        dependencies=replace(
            BASE_DEPENDENCIES,
            execute_prediction_phase=lambda **kwargs: None,
            load_authority=lambda _home: object(),
        ),
        environ={},
        stdout=stdout,
        stderr=stderr,
    )

    assert exit_code == 1
    assert stdout.getvalue() == ""
    assert "phase receipt" in stderr.getvalue()


def test_real_blocker_is_reported_without_printing_provider_secret(
    tmp_path: Path,
) -> None:
    state_dir = tmp_path / "operator-state"
    state_dir.mkdir()
    (state_dir / "approved-request.json").write_text(
        json.dumps({"request_id": "request-1", "status": "approved_unexecuted"}),
        encoding="utf-8",
    )
    key = "secret-provider-key-value-1234567890"

    def blocked(**kwargs: object) -> object:
        raise ValueError(f"provider blocked while holding {key}")

    stderr = io.StringIO()
    exit_code = main(
        [
            "predict",
            "--state-dir",
            str(state_dir),
            "--dataset-dir",
            str(tmp_path / "capsule"),
            "--bundle-root",
            str(tmp_path / "prediction"),
            *_runtime_argv(tmp_path),
        ],
        dependencies=replace(
            BASE_DEPENDENCIES,
            execute_prediction_phase=blocked,
            load_authority=lambda _home: object(),
        ),
        environ={"CPA_API_KEY": key},
        stdout=io.StringIO(),
        stderr=stderr,
    )

    assert exit_code == 1
    assert "provider blocked" in stderr.getvalue()
    assert key not in stderr.getvalue()
    assert "<redacted>" in stderr.getvalue()


def test_runtime_secret_paths_are_not_emitted_or_persisted(
    tmp_path: Path,
) -> None:
    state_dir = tmp_path / "operator-state"
    state_dir.mkdir()
    approved = {"request_id": "request-1", "status": "approved_unexecuted"}
    (state_dir / "approved-request.json").write_text(
        json.dumps(approved),
        encoding="utf-8",
    )
    receipt_path = tmp_path / "authority" / "prediction-authority.json"
    receipt_path.parent.mkdir()
    receipt_path.write_text("{}\n", encoding="utf-8")
    stdout = io.StringIO()

    exit_code = main(
        [
            "predict",
            "--state-dir",
            str(state_dir),
            "--dataset-dir",
            str(tmp_path / "capsule"),
            "--bundle-root",
            str(tmp_path / "prediction"),
            *_runtime_argv(tmp_path),
        ],
        dependencies=replace(
            BASE_DEPENDENCIES,
            execute_prediction_phase=lambda **kwargs: SimpleNamespace(
                phase="prediction_without_gold",
                authority_receipt_path=receipt_path,
            ),
            load_authority=lambda _home: object(),
        ),
        environ={"CPA_API_KEY": "provider-secret-value"},
        stdout=stdout,
        stderr=io.StringIO(),
    )

    assert exit_code == 0
    assert "provider-secret-value" not in stdout.getvalue()
    assert str(tmp_path / "secrets" / "cpa.env") not in stdout.getvalue()
    assert sorted(path.name for path in state_dir.iterdir()) == [
        "approved-request.json"
    ]
