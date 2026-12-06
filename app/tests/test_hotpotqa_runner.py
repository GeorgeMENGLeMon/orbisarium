from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil

import pytest

from getinfo.experiments.hotpotqa_benchmark import (
    FixtureHotpotQAEvidence,
    freeze_hotpotqa_fixture_benchmark,
)
from getinfo.experiments.hotpotqa_experiment import (
    HotpotQAModelRoute,
    compile_hotpotqa_fixture_experiment_request,
    load_hotpotqa_experiment_request,
)
from getinfo.experiments.hotpotqa_metrics import evaluator_identity
from getinfo.experiments.hotpotqa_runner import (
    cpa_driver_for_hotpotqa_request,
    deterministic_context_search,
    evaluate_hotpotqa_execution,
    execute_hotpotqa_request,
    load_hotpotqa_execution,
)
from getinfo.harness.capabilities import (
    ModelResponse,
    ProviderHealth,
    ProviderUsage,
)


def _request(
    tmp_path: Path,
    *,
    max_cost_usd: float = 0.0,
    max_model_calls: int | None = None,
) -> Path:
    rows = [
        {
            "_id": f"task-{index:03d}",
            "question": f"Which entity is linked to item {index}?",
            "answer": f"Entity {index}",
            "supporting_facts": [[f"Document {index}", 0]],
            "context": [
                [
                    f"Document {index}",
                    [f"Entity {index} is linked to item {index}."],
                ],
                [f"Distractor {index}", ["This paragraph is unrelated."]],
            ],
            "type": "bridge" if index % 2 else "comparison",
            "level": "hard" if index % 3 else "medium",
        }
        for index in range(50)
    ]
    source = tmp_path / "source.json"
    content = json.dumps(rows, ensure_ascii=False, sort_keys=True).encode("utf-8")
    source.write_bytes(content)
    evidence = FixtureHotpotQAEvidence(
        fixture_id="runner-contract-fixture",
        purpose="exercise runner boundaries without live promotion",
    )
    benchmark = freeze_hotpotqa_fixture_benchmark(
        source_path=source,
        output_dir=tmp_path / "benchmark",
        sample_size=50,
        evidence=evidence,
    )
    identity = evaluator_identity(seed=20260824, resample_count=200)
    request = compile_hotpotqa_fixture_experiment_request(
        benchmark_manifest_path=benchmark.manifest_path,
        output_path=tmp_path / "experiment" / "request.json",
        contract_run_id="shunyu-agent-systems-live-1",
        topic_id="topic-agent-systems",
        hypothesis_id="hypothesis-react-tool-loop",
        hypothesis_statement=(
            "A capped ReAct loop improves answer F1 and exact match over direct "
            "answering on one frozen HotpotQA workload."
        ),
        evaluator_identity=identity.payload,
        evidence=evidence,
        route=HotpotQAModelRoute(reasoning_effort="xhigh"),
        max_react_steps=5,
        search_top_k=1,
        max_cost_usd=max_cost_usd,
        max_model_calls=max_model_calls,
        timeout_seconds=600,
    )
    return request.request_path


class _FakeDriver:
    model = "gpt-5.6-sol"
    api_style = "responses"
    reasoning_effort = "xhigh"

    def __init__(
        self,
        *,
        health: str = "available",
        malformed: bool = False,
        empty_basis: bool = False,
        empty_rationale: bool = False,
        raise_once: bool = False,
        raise_healthcheck: bool = False,
        include_usage: bool = True,
        include_cost: bool = True,
        reported_cost_usd: float | None = 0.0,
        transient_failures: int = 0,
        transient_error_type: str = "timeout",
    ) -> None:
        self.health = health
        self.malformed = malformed
        self.empty_basis = empty_basis
        self.empty_rationale = empty_rationale
        self.raise_once = raise_once
        self.raise_healthcheck = raise_healthcheck
        self.include_usage = include_usage
        self.include_cost = include_cost
        self.reported_cost_usd = reported_cost_usd
        self.transient_failures = transient_failures
        self.transient_error_type = transient_error_type
        self.requests = []

    def healthcheck(self) -> ProviderHealth:
        if self.raise_healthcheck:
            raise ConnectionError("health endpoint detail must remain private")
        return ProviderHealth(
            provider="cpa_chatgpt",
            model=self.model,
            status=self.health,
            checked_at="2026-08-24T00:00:00+00:00",
            error_type="missing_credentials" if self.health == "unavailable" else None,
        )

    def generate_json(self, request):
        self.requests.append(request)
        if len(self.requests) <= self.transient_failures:
            return ModelResponse(
                status="failed",
                provider="cpa_chatgpt",
                model=self.model,
                error_type=self.transient_error_type,
            )
        if self.raise_once and len(self.requests) == 1:
            raise RuntimeError("provider detail must not escape into artifacts")
        task_id = str(request.metadata["task_id"])
        variant = str(request.metadata["variant"])
        step = int(request.metadata["step"])
        index = int(task_id.rsplit("-", 1)[1])
        if variant == "direct":
            output = {
                "answer": "wrong",
                "answer_basis": "" if self.empty_basis else "direct baseline",
            }
        elif self.malformed:
            output = {"action": "search", "query": "", "answer": ""}
        elif step == 0:
            output = {
                "action": "search",
                "query": f"Entity linked item {index}",
                "answer": "",
                "action_rationale": (
                    "" if self.empty_rationale else "Find the paragraph matching the item."
                ),
            }
        else:
            output = {
                "action": "finish",
                "query": "",
                "answer": f"Entity {index}",
                "action_rationale": (
                    "" if self.empty_rationale else "The retrieved paragraph states the answer."
                ),
            }
        return ModelResponse(
            status="completed",
            provider="cpa_chatgpt",
            model=self.model,
            output=output,
            usage=(
                ProviderUsage(
                    request_id=f"provider-{len(self.requests)}",
                    input_tokens=10,
                    output_tokens=3,
                    provider_reported_cost_usd=(
                        self.reported_cost_usd if self.include_cost else None
                    ),
                    configured_token_rate_estimate_usd=(
                        None if self.include_cost else None
                    ),
                )
                if self.include_usage
                else None
            ),
        )


def _rewrite_execution_artifact(
    execution,
    *,
    artifact_name: str,
    mutate,
) -> dict[str, object]:
    manifest = json.loads(execution.manifest_path.read_text(encoding="utf-8"))
    spec = manifest["artifacts"][artifact_name]
    artifact_path = execution.manifest_path.parent / spec["file"]
    rows = [
        json.loads(line)
        for line in artifact_path.read_text(encoding="utf-8").splitlines()
    ]
    mutate(rows, manifest)
    content = b"".join(
        json.dumps(
            row,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        + b"\n"
        for row in rows
    )
    artifact_path.write_bytes(content)
    spec["sha256"] = hashlib.sha256(content).hexdigest()
    spec["size_bytes"] = len(content)
    spec["record_count"] = len(rows)
    execution.manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return manifest


def test_deterministic_search_is_stable_bounded_and_uses_only_candidate_context() -> None:
    context = [
        ["Beta", ["A general distractor paragraph."]],
        ["Alpha", ["The target entity is linked to item seven."]],
        ["Gamma", ["Another item is unrelated."]],
    ]

    first = deterministic_context_search(
        query="target entity item seven",
        context=context,
        top_k=2,
    )
    second = deterministic_context_search(
        query="target entity item seven",
        context=context,
        top_k=2,
    )

    assert first == second
    assert [row["title"] for row in first] == ["Alpha", "Gamma"]
    assert all(set(row) == {"title", "sentences", "score", "paragraph_index"} for row in first)


def test_execution_and_evaluation_are_paired_complete_and_tamper_evident(tmp_path: Path) -> None:
    request_path = _request(tmp_path)
    driver = _FakeDriver()

    execution = execute_hotpotqa_request(
        request_path=request_path,
        output_dir=tmp_path / "execution",
        driver=driver,
        clock=lambda: 100.0,
    )

    assert execution.status == "completed"
    assert len(execution.direct_records) == 50
    assert len(execution.react_records) == 50
    assert all(record.status == "completed" for record in execution.direct_records)
    assert all(record.status == "completed" for record in execution.react_records)
    assert all(
        len(record.response_sha256) == record.model_calls
        and all(len(value) == 64 for value in record.response_sha256)
        for record in (*execution.direct_records, *execution.react_records)
    )
    assert len(driver.requests) == 150
    assert {request.metadata["variant"] for request in driver.requests} == {"direct", "react"}
    assert all("supporting_facts" not in request.prompt for request in driver.requests)
    assert all(request.no_content_log for request in driver.requests)
    assert execution.payload["model_route"]["model"] == "gpt-5.6-sol"
    assert execution.payload["model_route"]["reasoning_effort"] == "xhigh"
    assert execution.payload["usage"]["cost_accounting_mode"] == (
        "subscription_quota_zero_incremental_usd"
    )
    assert execution.payload["usage"]["usage_telemetry_complete"] is True
    assert execution.payload["usage"]["provider_attempts"] == 150
    assert execution.payload["usage"]["direct_context_paragraph_exposures"] == 100
    assert execution.payload["usage"]["react_context_paragraph_exposures"] == 50
    frozen_request = load_hotpotqa_experiment_request(request_path)
    assert execution.payload["workload_ids"] == list(frozen_request.workload_ids)

    result = evaluate_hotpotqa_execution(
        execution_manifest_path=execution.manifest_path,
        output_path=tmp_path / "evaluation" / "result.json",
    )
    assert result.status == "measured"
    assert result.metrics["direct_answer_f1"] == 0.0
    assert result.metrics["react_answer_f1"] == 1.0
    assert result.metrics["react_answer_f1_delta"] == 1.0
    assert result.metrics["react_exact_match_delta"] == 1.0
    assert result.falsified is False
    assert result.payload["hypothesis_id"] == "hypothesis-react-tool-loop"
    assert result.payload["benchmark_sha256"]
    assert result.payload["execution_sha256"] == execution.manifest_sha256

    assert not Path(execution.payload["request_path"]).is_absolute()
    moved_root = tmp_path.parent / f"{tmp_path.name}-moved"
    shutil.copytree(tmp_path, moved_root)
    moved = load_hotpotqa_execution(moved_root / "execution" / "manifest.json")
    assert moved.manifest_sha256 == execution.manifest_sha256

    tampered_manifest = json.loads(
        execution.manifest_path.read_text(encoding="utf-8")
    )
    tampered_manifest["usage"]["react_context_paragraph_exposures"] += 1
    execution.manifest_path.write_text(
        json.dumps(tampered_manifest, ensure_ascii=False, indent=2, sort_keys=True)
        + "\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="usage aggregate mismatch"):
        load_hotpotqa_execution(execution.manifest_path)

    execution.manifest_path.write_text(
        json.dumps(execution.payload, ensure_ascii=False, indent=2, sort_keys=True)
        + "\n",
        encoding="utf-8",
    )

    direct_path = execution.manifest_path.parent / "direct.jsonl"
    direct_path.write_text(direct_path.read_text(encoding="utf-8") + "{}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="SHA-256"):
        load_hotpotqa_execution(execution.manifest_path)


def test_execution_reload_rejects_symlinked_artifact_file(tmp_path: Path) -> None:
    execution = execute_hotpotqa_request(
        request_path=_request(tmp_path),
        output_dir=tmp_path / "execution",
        driver=_FakeDriver(),
        clock=lambda: 100.0,
    )
    direct_path = execution.manifest_path.parent / "direct.jsonl"
    external_path = tmp_path / "external-direct.jsonl"
    external_path.write_bytes(direct_path.read_bytes())
    direct_path.unlink()
    direct_path.symlink_to(external_path)

    with pytest.raises(ValueError, match="symlink"):
        load_hotpotqa_execution(execution.manifest_path)


def test_transient_provider_failure_is_retried_once_and_fully_accounted(
    tmp_path: Path,
) -> None:
    driver = _FakeDriver(transient_failures=1)

    execution = execute_hotpotqa_request(
        request_path=_request(tmp_path),
        output_dir=tmp_path / "execution-retry",
        driver=driver,
        clock=lambda: 100.0,
    )

    assert execution.status == "completed"
    assert len(driver.requests) == 151
    assert execution.direct_records[0].model_calls == 1
    assert execution.direct_records[0].provider_attempts == 2
    assert all(
        record.provider_attempts == record.model_calls
        for record in (
            *execution.direct_records[1:],
            *execution.react_records,
        )
    )
    assert execution.payload["usage"]["model_calls"] == 150
    assert execution.payload["usage"]["provider_attempts"] == 151
    reloaded = load_hotpotqa_execution(execution.manifest_path)
    assert reloaded.direct_records[0].provider_attempts == 2


def test_non_retryable_structured_output_failure_is_not_retried(tmp_path: Path) -> None:
    driver = _FakeDriver(empty_basis=True)

    execution = execute_hotpotqa_request(
        request_path=_request(tmp_path),
        output_dir=tmp_path / "execution-no-schema-retry",
        driver=driver,
        clock=lambda: 100.0,
    )

    assert execution.direct_records[0].failure_kind == "invalid_structured_output"
    assert execution.direct_records[0].provider_attempts == 1
    assert len(driver.requests) == 150


def test_retry_attempt_cannot_overshoot_frozen_provider_attempt_budget(
    tmp_path: Path,
) -> None:
    driver = _FakeDriver(transient_failures=1)

    execution = execute_hotpotqa_request(
        request_path=_request(tmp_path, max_model_calls=1),
        output_dir=tmp_path / "retry-budget",
        driver=driver,
        clock=lambda: 100.0,
    )

    assert execution.status == "partial"
    assert execution.failure_kind == "model_call_budget_exhausted"
    assert len(driver.requests) == 1
    assert execution.direct_records[0].provider_attempts == 1
    assert execution.payload["usage"]["provider_attempts"] == 1


def test_execution_reload_rejects_symlinked_artifact_parent_and_resolved_escape(
    tmp_path: Path,
) -> None:
    execution = execute_hotpotqa_request(
        request_path=_request(tmp_path),
        output_dir=tmp_path / "execution",
        driver=_FakeDriver(),
        clock=lambda: 100.0,
    )
    manifest = json.loads(execution.manifest_path.read_text(encoding="utf-8"))
    react_path = execution.manifest_path.parent / "react.jsonl"
    external_dir = tmp_path / "external-artifacts"
    external_dir.mkdir()
    (external_dir / "react.jsonl").write_bytes(react_path.read_bytes())
    linked_parent = execution.manifest_path.parent / "linked-artifacts"
    linked_parent.symlink_to(external_dir, target_is_directory=True)
    manifest["artifacts"]["react"]["file"] = "linked-artifacts/react.jsonl"
    execution.manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="symlink|escapes the execution root"):
        load_hotpotqa_execution(execution.manifest_path)


def test_completed_reload_rejects_stripped_required_usage_fields(
    tmp_path: Path,
) -> None:
    execution = execute_hotpotqa_request(
        request_path=_request(tmp_path),
        output_dir=tmp_path / "execution",
        driver=_FakeDriver(),
        clock=lambda: 100.0,
    )

    def strip_fields(rows, manifest) -> None:
        for field in (
            "model_calls",
            "tool_steps",
            "latency_seconds",
            "input_tokens",
            "output_tokens",
            "context_paragraph_exposures",
            "estimated_cost_usd",
        ):
            rows[0].pop(field)
        usage = manifest["usage"]
        usage["usage_telemetry_complete"] = False
        usage["model_calls"] -= 1
        usage["input_tokens"] -= 10
        usage["output_tokens"] -= 3
        usage["direct_context_paragraph_exposures"] -= 2

    _rewrite_execution_artifact(
        execution,
        artifact_name="direct",
        mutate=strip_fields,
    )

    with pytest.raises(ValueError, match="required task-record fields"):
        load_hotpotqa_execution(execution.manifest_path)


@pytest.mark.parametrize(
    ("tamper_kind", "expected_error"),
    [
        ("zero_model_calls", "positive model_calls"),
        ("excess_provider_attempts", "frozen retry policy"),
        ("blank_provider_id", "provider request IDs"),
        ("duplicate_provider_id", "provider request IDs"),
        ("negative_input_tokens", "token counts"),
        ("negative_cost", "cost cannot be negative"),
        ("usage_incomplete", "usage_telemetry_complete=true"),
        ("direct_exposure", "direct context exposure"),
        ("react_model_calls", "ReAct model_calls"),
        ("react_tool_steps", "ReAct tool_steps"),
        ("react_exposure", "ReAct context exposure"),
        ("prompt_hash", "prompt hash"),
        ("response_hash", "response hash"),
    ],
)
def test_completed_reload_rejects_self_consistent_counter_tampering(
    tmp_path: Path,
    tamper_kind: str,
    expected_error: str,
) -> None:
    execution = execute_hotpotqa_request(
        request_path=_request(tmp_path),
        output_dir=tmp_path / "execution",
        driver=_FakeDriver(),
        clock=lambda: 100.0,
    )
    artifact_name = "direct" if tamper_kind in {
        "zero_model_calls",
        "excess_provider_attempts",
        "blank_provider_id",
        "duplicate_provider_id",
        "negative_input_tokens",
        "negative_cost",
        "usage_incomplete",
        "direct_exposure",
        "prompt_hash",
        "response_hash",
    } else "react"

    def tamper(rows, manifest) -> None:
        row = rows[0]
        usage = manifest["usage"]
        if tamper_kind == "zero_model_calls":
            row["model_calls"] = 0
            row["prompt_sha256"] = []
            row["response_sha256"] = []
            row["provider_request_ids"] = []
            usage["model_calls"] -= 1
        elif tamper_kind == "excess_provider_attempts":
            row["provider_attempts"] = 3
            usage["provider_attempts"] += 2
        elif tamper_kind == "blank_provider_id":
            row["provider_request_ids"] = [""]
        elif tamper_kind == "duplicate_provider_id":
            rows[1]["provider_request_ids"] = row["provider_request_ids"]
        elif tamper_kind == "negative_input_tokens":
            row["input_tokens"] = -1
            usage["input_tokens"] -= 11
        elif tamper_kind == "negative_cost":
            row["estimated_cost_usd"] = -1.0
            usage["estimated_cost_usd"] -= 1.0
            usage["incremental_cash_cost_usd"] -= 1.0
        elif tamper_kind == "usage_incomplete":
            usage["usage_telemetry_complete"] = False
        elif tamper_kind == "direct_exposure":
            row["context_paragraph_exposures"] = 1
            usage["direct_context_paragraph_exposures"] -= 1
        elif tamper_kind == "react_model_calls":
            row["model_calls"] = 1
            row["prompt_sha256"] = row["prompt_sha256"][:1]
            row["response_sha256"] = row["response_sha256"][:1]
            row["provider_request_ids"] = row["provider_request_ids"][:1]
            usage["model_calls"] -= 1
        elif tamper_kind == "react_tool_steps":
            row["tool_steps"] = 0
            usage["tool_steps"] -= 1
        elif tamper_kind == "react_exposure":
            row["context_paragraph_exposures"] = 0
            usage["react_context_paragraph_exposures"] -= 1
        elif tamper_kind == "prompt_hash":
            row["prompt_sha256"] = ["0" * 64]
        elif tamper_kind == "response_hash":
            row["response_sha256"] = ["not-a-sha256"]
        else:  # pragma: no cover - the parametrization is exhaustive.
            raise AssertionError(tamper_kind)

    _rewrite_execution_artifact(
        execution,
        artifact_name=artifact_name,
        mutate=tamper,
    )

    with pytest.raises(ValueError, match=expected_error):
        load_hotpotqa_execution(execution.manifest_path)


def test_unavailable_route_is_blocked_without_spending_calls(tmp_path: Path) -> None:
    request_path = _request(tmp_path)
    driver = _FakeDriver(health="unavailable")

    execution = execute_hotpotqa_request(
        request_path=request_path,
        output_dir=tmp_path / "blocked-execution",
        driver=driver,
    )

    assert execution.status == "blocked"
    assert execution.failure_kind == "missing_credentials"
    assert driver.requests == []
    assert execution.direct_records == ()
    assert execution.react_records == ()


def test_invalid_react_action_is_partial_not_promoted(tmp_path: Path) -> None:
    request_path = _request(tmp_path)
    driver = _FakeDriver(malformed=True)

    execution = execute_hotpotqa_request(
        request_path=request_path,
        output_dir=tmp_path / "partial-execution",
        driver=driver,
        clock=lambda: 100.0,
    )

    assert execution.status == "partial"
    assert len(execution.direct_records) == 50
    assert len(execution.react_records) == 50
    assert all(record.status == "failed" for record in execution.react_records)
    with pytest.raises(ValueError, match="not complete"):
        evaluate_hotpotqa_execution(
            execution_manifest_path=execution.manifest_path,
            output_path=tmp_path / "invalid-result.json",
        )


@pytest.mark.parametrize(
    ("driver", "expected_failure"),
    [
        (_FakeDriver(empty_basis=True), "invalid_structured_output"),
        (_FakeDriver(empty_rationale=True), "invalid_structured_output"),
        (_FakeDriver(include_usage=False), "missing_usage_telemetry"),
        (_FakeDriver(include_cost=False), "unknown_cost_telemetry"),
    ],
)
def test_incomplete_schema_or_usage_is_truthful_partial_not_promoted(
    tmp_path: Path,
    driver: _FakeDriver,
    expected_failure: str,
) -> None:
    request_path = _request(tmp_path)

    execution = execute_hotpotqa_request(
        request_path=request_path,
        output_dir=tmp_path / expected_failure,
        driver=driver,
        clock=lambda: 100.0,
    )

    assert execution.status == "partial"
    failures = {
        record.failure_kind
        for record in (*execution.direct_records, *execution.react_records)
    }
    assert expected_failure in failures
    assert execution.payload["usage"]["usage_telemetry_complete"] is False
    with pytest.raises(ValueError, match="not complete"):
        evaluate_hotpotqa_execution(
            execution_manifest_path=execution.manifest_path,
            output_path=tmp_path / f"{expected_failure}-result.json",
        )


def test_driver_exception_becomes_redacted_partial_manifest(tmp_path: Path) -> None:
    request_path = _request(tmp_path)
    driver = _FakeDriver(raise_once=True)

    execution = execute_hotpotqa_request(
        request_path=request_path,
        output_dir=tmp_path / "driver-exception",
        driver=driver,
        clock=lambda: 100.0,
    )

    assert execution.status == "partial"
    assert execution.direct_records[0].failure_kind == "driver_exception_RuntimeError"
    assert "provider detail" not in execution.manifest_path.read_text(encoding="utf-8")


def test_healthcheck_exception_becomes_redacted_blocked_manifest(tmp_path: Path) -> None:
    request_path = _request(tmp_path)
    driver = _FakeDriver(raise_healthcheck=True)

    execution = execute_hotpotqa_request(
        request_path=request_path,
        output_dir=tmp_path / "health-exception",
        driver=driver,
        clock=lambda: 100.0,
    )

    assert execution.status == "blocked"
    assert execution.failure_kind == "provider_health_exception_ConnectionError"
    assert driver.requests == []
    assert "health endpoint detail" not in execution.manifest_path.read_text(
        encoding="utf-8"
    )


def test_runtime_cost_gate_stops_after_first_over_budget_call(tmp_path: Path) -> None:
    request_path = _request(tmp_path, max_cost_usd=0.0)
    driver = _FakeDriver(reported_cost_usd=0.01)

    execution = execute_hotpotqa_request(
        request_path=request_path,
        output_dir=tmp_path / "over-budget",
        driver=driver,
        clock=lambda: 100.0,
    )

    assert execution.status == "partial"
    assert execution.failure_kind == "cost_budget_exceeded"
    assert len(driver.requests) == 1
    assert len(execution.direct_records) == 1
    assert execution.react_records == ()
    assert execution.payload["usage"]["estimated_cost_usd"] == 0.01


def test_react_internal_steps_cannot_overshoot_frozen_model_call_budget(
    tmp_path: Path,
) -> None:
    request_path = _request(tmp_path, max_model_calls=2)
    driver = _FakeDriver()

    execution = execute_hotpotqa_request(
        request_path=request_path,
        output_dir=tmp_path / "call-budget",
        driver=driver,
        clock=lambda: 100.0,
    )

    assert execution.status == "partial"
    assert execution.failure_kind == "model_call_budget_exhausted"
    assert len(driver.requests) == 2
    assert len(execution.direct_records) == 1
    assert len(execution.react_records) == 1
    assert execution.react_records[0].model_calls == 1
    assert execution.react_records[0].failure_kind == "model_call_budget_exhausted"


def test_degraded_route_is_blocked_before_model_calls(tmp_path: Path) -> None:
    request_path = _request(tmp_path)
    driver = _FakeDriver(health="degraded")

    execution = execute_hotpotqa_request(
        request_path=request_path,
        output_dir=tmp_path / "degraded",
        driver=driver,
    )

    assert execution.status == "blocked"
    assert execution.failure_kind == "provider_health_degraded"
    assert driver.requests == []


def test_cpa_driver_is_derived_from_frozen_route_with_zero_incremental_pricing(
    tmp_path: Path,
) -> None:
    request_path = _request(tmp_path)
    env = {
        "GETINFO_CPA_BASE_URL": "http://127.0.0.1:8081/v1",
        "GETINFO_CPA_API_KEY": "secret-never-persisted",
    }

    driver = cpa_driver_for_hotpotqa_request(request_path=request_path, env=env)

    assert driver.model == "gpt-5.6-sol"
    assert driver.api_style == "responses"
    assert driver.reasoning_effort == "xhigh"
    assert driver.strict_output_schema is True
    assert driver.pricing == {
        "input_usd_per_million": 0.0,
        "output_usd_per_million": 0.0,
    }
    request_text = request_path.read_text(encoding="utf-8")
    assert "secret-never-persisted" not in request_text
