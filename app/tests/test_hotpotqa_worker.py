from __future__ import annotations

import json
from pathlib import Path

import pytest

from getinfo.experiments.hotpotqa_benchmark import (
    FixtureHotpotQAEvidence,
    freeze_hotpotqa_fixture_benchmark,
)
from getinfo.experiments.hotpotqa_experiment import (
    HotpotQAModelRoute,
    compile_hotpotqa_fixture_experiment_request,
)
from getinfo.experiments.hotpotqa_metrics import evaluator_identity
from getinfo.experiments.hotpotqa_worker import (
    run_hotpotqa_evaluation_worker,
    run_hotpotqa_prediction_worker,
    run_hotpotqa_worker,
)
from getinfo.harness.capabilities import ModelResponse, ProviderHealth, ProviderUsage


def _request(tmp_path: Path) -> Path:
    rows = [
        {
            "_id": f"task-{index:03d}",
            "question": f"Which entity is linked to item {index}?",
            "answer": f"Entity {index}",
            "supporting_facts": [[f"Document {index}", 0]],
            "context": [
                [f"Document {index}", [f"Entity {index} is linked to item {index}."]],
                [f"Distractor {index}", ["Unrelated paragraph."]],
            ],
            "type": "bridge",
            "level": "hard",
        }
        for index in range(50)
    ]
    bundle_root = tmp_path / "bundle"
    source = tmp_path / "source.json"
    content = json.dumps(rows, sort_keys=True).encode("utf-8")
    source.write_bytes(content)
    evidence = FixtureHotpotQAEvidence(
        fixture_id="worker-contract-fixture",
        purpose="exercise worker orchestration without live promotion",
    )
    benchmark = freeze_hotpotqa_fixture_benchmark(
        source_path=source,
        output_dir=bundle_root / "benchmark",
        evidence=evidence,
    )
    return compile_hotpotqa_fixture_experiment_request(
        benchmark_manifest_path=benchmark.manifest_path,
        output_path=bundle_root / "experiment" / "request.json",
        contract_run_id="worker-test-run",
        topic_id="topic-agent-systems",
        hypothesis_id="hypothesis-react",
        hypothesis_statement="Capped ReAct improves paired answer quality.",
        evaluator_identity=evaluator_identity(seed=7, resample_count=100).payload,
        evidence=evidence,
        route=HotpotQAModelRoute(reasoning_effort="xhigh"),
        max_react_steps=2,
        search_top_k=1,
        timeout_seconds=600,
        per_call_timeout_seconds=60,
    ).request_path


class _Driver:
    model = "gpt-5.6-sol"
    api_style = "responses"
    reasoning_effort = "xhigh"

    def __init__(self, *, health: str = "available") -> None:
        self.health = health
        self.calls = 0

    def healthcheck(self) -> ProviderHealth:
        return ProviderHealth(
            provider="cpa_chatgpt",
            model=self.model,
            status=self.health,
            checked_at="2026-08-24T00:00:00+00:00",
            error_type="missing_credentials" if self.health == "unavailable" else None,
        )

    def generate_json(self, request) -> ModelResponse:
        self.calls += 1
        task_id = str(request.metadata["task_id"])
        index = int(task_id.rsplit("-", 1)[1])
        if request.metadata["variant"] == "direct":
            output = {"answer": "wrong", "answer_basis": "all-context baseline"}
        elif request.metadata["step"] == 0:
            output = {
                "action": "search",
                "query": f"Entity item {index}",
                "answer": "",
                "action_rationale": "Search the matching public paragraph.",
            }
        else:
            output = {
                "action": "finish",
                "query": "",
                "answer": f"Entity {index}",
                "action_rationale": "The retrieved paragraph states this answer.",
            }
        return ModelResponse(
            status="completed",
            provider="cpa_chatgpt",
            model=self.model,
            output=output,
            usage=ProviderUsage(
                request_id=f"provider-{self.calls}",
                input_tokens=10,
                output_tokens=4,
                configured_token_rate_estimate_usd=0.0,
            ),
        )


def test_worker_executes_evaluates_and_writes_secret_free_receipt(tmp_path: Path) -> None:
    request_path = _request(tmp_path)
    times = iter(("2026-08-24T01:00:00+00:00", "2026-08-24T01:01:00+00:00"))

    bundle_root = request_path.parent.parent
    outcome = run_hotpotqa_worker(
        request_path=request_path,
        output_dir=bundle_root,
        driver=_Driver(),
        now=lambda: next(times),
    )

    assert outcome.status == "completed"
    assert outcome.exit_code == 0
    assert outcome.execution.status == "completed"
    assert outcome.evaluation is not None
    assert outcome.receipt_path.is_file()
    receipt = json.loads(outcome.receipt_path.read_text(encoding="utf-8"))
    assert receipt["request_sha256"] == outcome.execution.payload["request_sha256"]
    assert receipt["execution_sha256"] == outcome.execution.manifest_sha256
    assert receipt["evaluation_sha256"] == outcome.evaluation.result_sha256
    assert receipt["started_at"] < receipt["finished_at"]
    assert "api_key" not in outcome.receipt_path.read_text(encoding="utf-8").lower()


def test_worker_preserves_blocked_state_without_evaluation(tmp_path: Path) -> None:
    request_path = _request(tmp_path)
    times = iter(("2026-08-24T01:00:00+00:00", "2026-08-24T01:00:01+00:00"))

    bundle_root = request_path.parent.parent
    outcome = run_hotpotqa_worker(
        request_path=request_path,
        output_dir=bundle_root,
        driver=_Driver(health="unavailable"),
        now=lambda: next(times),
    )

    assert outcome.status == "blocked"
    assert outcome.exit_code == 2
    assert outcome.evaluation is None
    assert not (bundle_root / "evaluation" / "result.json").exists()


def test_worker_refuses_to_mix_with_an_existing_output_directory(tmp_path: Path) -> None:
    request_path = _request(tmp_path)
    output_dir = request_path.parent.parent
    (output_dir / "execution").mkdir()
    (output_dir / "execution" / "foreign.txt").write_text(
        "do not overwrite",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="already contains result artifacts"):
        run_hotpotqa_worker(
            request_path=request_path,
            output_dir=output_dir,
            driver=_Driver(),
        )


def test_prediction_and_evaluation_are_physically_separate_phases(
    tmp_path: Path,
) -> None:
    request_path = _request(tmp_path)
    bundle_root = request_path.parent.parent
    manifest = json.loads(
        (bundle_root / "benchmark" / "manifest.json").read_text(encoding="utf-8")
    )
    gold_path = bundle_root / "benchmark" / manifest["artifacts"]["gold"]["file"]
    gold_content = gold_path.read_bytes()
    gold_path.unlink()
    prediction_times = iter(
        ("2026-08-24T02:00:00+00:00", "2026-08-24T02:01:00+00:00")
    )

    prediction = run_hotpotqa_prediction_worker(
        request_path=request_path,
        output_dir=bundle_root,
        driver=_Driver(),
        now=lambda: next(prediction_times),
    )

    assert prediction.status == "completed"
    assert not (bundle_root / "evaluation").exists()
    prediction_receipt = json.loads(
        prediction.receipt_path.read_text(encoding="utf-8")
    )
    assert prediction_receipt["phase"] == "prediction_only"
    assert prediction_receipt["evaluator_invoked"] is False
    assert prediction_receipt["gold_artifact_present_before_execution"] is False

    gold_path.write_bytes(gold_content)
    evaluation_times = iter(
        ("2026-08-24T02:02:00+00:00", "2026-08-24T02:03:00+00:00")
    )
    evaluation = run_hotpotqa_evaluation_worker(
        execution_manifest_path=prediction.execution.manifest_path,
        output_dir=bundle_root / "evaluation",
        now=lambda: next(evaluation_times),
    )

    assert evaluation.status == "measured"
    evaluation_receipt = json.loads(
        evaluation.receipt_path.read_text(encoding="utf-8")
    )
    assert evaluation_receipt["phase"] == "evaluation_only"
    assert evaluation_receipt["model_provider_invoked"] is False
    assert evaluation_receipt["execution_sha256"] == prediction.execution.manifest_sha256


def test_prediction_refuses_any_bundle_that_contains_gold(tmp_path: Path) -> None:
    request_path = _request(tmp_path)

    with pytest.raises(ValueError, match="must not contain evaluator-only gold"):
        run_hotpotqa_prediction_worker(
            request_path=request_path,
            output_dir=request_path.parent.parent,
            driver=_Driver(),
        )
