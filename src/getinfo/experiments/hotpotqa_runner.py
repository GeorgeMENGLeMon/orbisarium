from __future__ import annotations

import hashlib
import json
import math
import os
import re
import time
from collections.abc import Mapping
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable, Protocol, Sequence

from getinfo.experiments.hotpotqa_benchmark import (
    load_frozen_hotpotqa_benchmark,
    load_hotpotqa_model_execution_benchmark,
)
from getinfo.experiments.hotpotqa_experiment import (
    HotpotQAExperimentRequest,
    load_hotpotqa_experiment_request,
)
from getinfo.experiments.hotpotqa_metrics import (
    AnswerRecord,
    aggregate_paired_results,
    paired_bootstrap_ci,
)
from getinfo.harness.capabilities import ModelRequest, ModelResponse, ProviderHealth
from getinfo.harness.adapters.cpa import CpaDriver


_TOKEN = re.compile(r"\w+", flags=re.UNICODE)
_SHA256_HEX = re.compile(r"[0-9a-f]{64}")
_COMPLETED_TASK_FIELDS = frozenset(
    {
        "task_id",
        "variant",
        "status",
        "answer",
        "answer_basis",
        "prompt_sha256",
        "response_sha256",
        "provider_request_ids",
        "model_calls",
        "provider_attempts",
        "tool_steps",
        "latency_seconds",
        "input_tokens",
        "output_tokens",
        "context_paragraph_exposures",
        "estimated_cost_usd",
        "failure_kind",
        "transcript",
    }
)


class HotpotQAModelDriver(Protocol):
    model: str
    api_style: str
    reasoning_effort: str

    def healthcheck(self) -> ProviderHealth: ...

    def generate_json(self, request: ModelRequest) -> ModelResponse: ...


def cpa_driver_for_hotpotqa_request(
    *,
    request_path: Path,
    env: Mapping[str, str] | None = None,
) -> CpaDriver:
    experiment = load_hotpotqa_experiment_request(request_path)
    route = experiment.payload["model_route"]
    effort = str(route["reasoning_effort"])
    return CpaDriver(
        model=str(route["model"]),
        api_style=str(route["api_style"]),
        reasoning_tier="xhigh" if effort in {"xhigh", "max"} else "high",
        reasoning_effort=effort,
        strict_output_schema=True,
        env=env,
        pricing={
            "input_usd_per_million": 0.0,
            "output_usd_per_million": 0.0,
        },
    )


@dataclass(frozen=True, slots=True)
class HotpotQATaskExecution:
    task_id: str
    variant: str
    status: str
    answer: str
    answer_basis: str
    prompt_sha256: tuple[str, ...]
    response_sha256: tuple[str, ...]
    provider_request_ids: tuple[str, ...]
    model_calls: int
    provider_attempts: int
    tool_steps: int
    latency_seconds: float
    input_tokens: int
    output_tokens: int
    context_paragraph_exposures: int
    estimated_cost_usd: float
    failure_kind: str | None
    transcript: tuple[dict[str, Any], ...]


@dataclass(frozen=True, slots=True)
class HotpotQAExecution:
    manifest_path: Path
    manifest_sha256: str
    status: str
    failure_kind: str | None
    direct_records: tuple[HotpotQATaskExecution, ...]
    react_records: tuple[HotpotQATaskExecution, ...]
    payload: dict[str, Any]


@dataclass(frozen=True, slots=True)
class HotpotQAEvaluation:
    result_path: Path
    result_sha256: str
    status: str
    metrics: dict[str, float]
    falsified: bool
    payload: dict[str, Any]


def _canonical_bytes(value: object) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _jsonl_bytes(rows: Sequence[dict[str, Any]]) -> bytes:
    return b"".join(_canonical_bytes(row) + b"\n" for row in rows)


def _write_immutable(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.read_bytes() != content:
            raise ValueError(f"immutable HotpotQA artifact already differs: {path}")
        return
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes(content)
    temporary.replace(path)


def _verified_regular_file(
    path: Path,
    *,
    root: Path,
    label: str,
    root_label: str,
) -> Path:
    """Return a resolved file only when its in-root path chain has no symlink."""

    candidate = Path(os.path.abspath(path))
    lexical_root = Path(os.path.abspath(root))
    try:
        relative = candidate.relative_to(lexical_root)
    except ValueError as exc:
        raise ValueError(f"HotpotQA {label} escapes the {root_label}") from exc

    current = lexical_root
    if current.is_symlink():
        raise ValueError(f"HotpotQA {label} path contains a symlink")
    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            raise ValueError(f"HotpotQA {label} path contains a symlink")

    try:
        resolved_root = lexical_root.resolve(strict=True)
        resolved = candidate.resolve(strict=True)
    except (FileNotFoundError, NotADirectoryError) as exc:
        raise ValueError(f"HotpotQA {label} is missing") from exc
    if not resolved.is_relative_to(resolved_root):
        raise ValueError(f"HotpotQA {label} escapes the {root_label}")
    if not resolved.is_file():
        raise ValueError(f"HotpotQA {label} must be a regular file")
    return resolved


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    try:
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"HotpotQA execution artifact is invalid JSONL: {path.name}") from exc
    if any(not isinstance(row, dict) for row in rows):
        raise ValueError(f"HotpotQA execution artifact rows must be objects: {path.name}")
    return rows


def _tokens(value: str) -> tuple[str, ...]:
    return tuple(token.lower() for token in _TOKEN.findall(str(value)))


def deterministic_context_search(
    *,
    query: str,
    context: Sequence[Sequence[object]],
    top_k: int,
) -> list[dict[str, Any]]:
    normalized_query = str(query or "").strip()
    if not normalized_query:
        raise ValueError("frozen context search requires a query")
    if isinstance(top_k, bool) or int(top_k) <= 0:
        raise ValueError("frozen context search top_k must be positive")
    query_tokens = set(_tokens(normalized_query))
    ranked: list[tuple[int, float, int, dict[str, Any]]] = []
    for paragraph_index, paragraph in enumerate(context):
        if not isinstance(paragraph, Sequence) or len(paragraph) != 2:
            raise ValueError("frozen context paragraph is invalid")
        title = str(paragraph[0])
        raw_sentences = paragraph[1]
        if not isinstance(raw_sentences, Sequence) or isinstance(raw_sentences, str):
            raise ValueError("frozen context sentences are invalid")
        sentences = [str(sentence) for sentence in raw_sentences]
        paragraph_tokens = _tokens(" ".join([title, *sentences]))
        overlap = len(query_tokens.intersection(paragraph_tokens))
        density = overlap / max(1, len(set(paragraph_tokens)))
        row = {
            "title": title,
            "sentences": sentences,
            "score": overlap,
            "paragraph_index": paragraph_index,
        }
        ranked.append((-overlap, -density, paragraph_index, row))
    ranked.sort(key=lambda item: (item[0], item[1], item[2]))
    return [item[3] for item in ranked[: min(int(top_k), len(ranked))]]


def _artifact_spec(filename: str, content: bytes, count: int) -> dict[str, Any]:
    return {
        "file": filename,
        "sha256": _sha256(content),
        "size_bytes": len(content),
        "record_count": count,
    }


def _strict_int(row: Mapping[str, Any], field: str) -> int:
    value = row[field]
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"HotpotQA completed task {field} must be an integer")
    return value


def _strict_number(row: Mapping[str, Any], field: str) -> float:
    value = row[field]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"HotpotQA completed task {field} must be numeric")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"HotpotQA completed task {field} must be finite")
    return result


def _task_record(
    row: dict[str, Any],
    *,
    strict_completed: bool = False,
) -> HotpotQATaskExecution:
    if strict_completed:
        missing = sorted(_COMPLETED_TASK_FIELDS - set(row))
        if missing:
            raise ValueError(
                "HotpotQA completed artifact is missing required task-record fields: "
                + ", ".join(missing)
            )
    transcript = row.get("transcript")
    if not isinstance(transcript, list) or any(not isinstance(item, dict) for item in transcript):
        raise ValueError("HotpotQA task transcript is invalid")
    prompt_hashes = row.get("prompt_sha256")
    response_hashes = row.get("response_sha256")
    request_ids = row.get("provider_request_ids")
    if not isinstance(prompt_hashes, list) or any(not isinstance(item, str) for item in prompt_hashes):
        raise ValueError("HotpotQA task prompt hashes are invalid")
    if not isinstance(response_hashes, list) or any(
        not isinstance(item, str) for item in response_hashes
    ):
        raise ValueError("HotpotQA task response hashes are invalid")
    if not isinstance(request_ids, list) or any(not isinstance(item, str) for item in request_ids):
        raise ValueError("HotpotQA task provider request IDs are invalid")
    if strict_completed:
        for field in ("task_id", "variant", "status", "answer", "answer_basis"):
            if not isinstance(row[field], str) or not row[field].strip():
                raise ValueError(f"HotpotQA completed task {field} must be non-empty")
        failure_kind = row["failure_kind"]
        if failure_kind is not None:
            raise ValueError("HotpotQA completed task failure_kind must be null")
        model_calls = _strict_int(row, "model_calls")
        provider_attempts = _strict_int(row, "provider_attempts")
        tool_steps = _strict_int(row, "tool_steps")
        input_tokens = _strict_int(row, "input_tokens")
        output_tokens = _strict_int(row, "output_tokens")
        exposures = _strict_int(row, "context_paragraph_exposures")
        latency = _strict_number(row, "latency_seconds")
        cost = _strict_number(row, "estimated_cost_usd")
    else:
        failure_kind = row.get("failure_kind")
        model_calls = int(row.get("model_calls") or 0)
        provider_attempts = int(row.get("provider_attempts") or model_calls)
        tool_steps = int(row.get("tool_steps") or 0)
        input_tokens = int(row.get("input_tokens") or 0)
        output_tokens = int(row.get("output_tokens") or 0)
        exposures = int(row.get("context_paragraph_exposures") or 0)
        latency = float(row.get("latency_seconds") or 0.0)
        cost = float(row.get("estimated_cost_usd") or 0.0)
    record = HotpotQATaskExecution(
        task_id=str(row.get("task_id") or ""),
        variant=str(row.get("variant") or ""),
        status=str(row.get("status") or ""),
        answer=str(row.get("answer") or ""),
        answer_basis=str(row.get("answer_basis") or ""),
        prompt_sha256=tuple(prompt_hashes),
        response_sha256=tuple(response_hashes),
        provider_request_ids=tuple(request_ids),
        model_calls=model_calls,
        provider_attempts=provider_attempts,
        tool_steps=tool_steps,
        latency_seconds=latency,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        context_paragraph_exposures=exposures,
        estimated_cost_usd=cost,
        failure_kind=(str(failure_kind) if failure_kind else None),
        transcript=tuple(transcript),
    )
    if strict_completed:
        if record.status != "completed":
            raise ValueError("HotpotQA completed artifact contains a non-completed task")
        if record.model_calls <= 0:
            raise ValueError("HotpotQA completed task requires positive model_calls")
        if record.provider_attempts < record.model_calls:
            raise ValueError(
                "HotpotQA completed task provider_attempts cannot be below model_calls"
            )
        if record.tool_steps < 0:
            raise ValueError("HotpotQA completed task tool_steps cannot be negative")
        if record.latency_seconds < 0:
            raise ValueError("HotpotQA completed task latency cannot be negative")
        if record.input_tokens < 0 or record.output_tokens < 0:
            raise ValueError("HotpotQA completed task token counts cannot be negative")
        if record.context_paragraph_exposures < 0:
            raise ValueError("HotpotQA completed task context exposure cannot be negative")
        if record.estimated_cost_usd < 0:
            raise ValueError("HotpotQA completed task cost cannot be negative")
        if len(record.prompt_sha256) != record.model_calls or any(
            not _SHA256_HEX.fullmatch(item) for item in record.prompt_sha256
        ):
            raise ValueError("HotpotQA completed task prompt hashes are incomplete")
        if len(record.response_sha256) != record.model_calls or any(
            not _SHA256_HEX.fullmatch(item) for item in record.response_sha256
        ):
            raise ValueError("HotpotQA completed task response hashes are incomplete")
        if len(record.provider_request_ids) != record.model_calls or any(
            not item.strip() for item in record.provider_request_ids
        ):
            raise ValueError("HotpotQA completed task provider request IDs are incomplete")
        if len(set(record.provider_request_ids)) != len(record.provider_request_ids):
            raise ValueError("HotpotQA completed task provider request IDs are duplicated")
    elif record.context_paragraph_exposures < 0:
        raise ValueError("HotpotQA context paragraph exposures cannot be negative")
    return record


def _validate_completed_record(
    *,
    record: HotpotQATaskExecution,
    experiment: HotpotQAExperimentRequest,
    task: Mapping[str, Any],
) -> None:
    context = task.get("context")
    if not isinstance(context, list):
        raise ValueError("HotpotQA frozen task context is invalid")
    max_attempts = int(
        experiment.payload["retry_policy"][
            "max_provider_attempts_per_logical_call"
        ]
    )
    if record.provider_attempts > record.model_calls * max_attempts:
        raise ValueError("HotpotQA provider_attempts exceed the frozen retry policy")
    if record.variant == "direct":
        prompt = str(
            experiment.payload["variants"]["direct"]["prompt_template"]
        ).format(
            question=task["question"],
            context=json.dumps(context, ensure_ascii=False, separators=(",", ":")),
        )
        expected_hashes = (_sha256(prompt.encode("utf-8")),)
        if record.prompt_sha256 != expected_hashes:
            raise ValueError("HotpotQA direct prompt hash does not match the frozen task")
        if record.model_calls != 1:
            raise ValueError("HotpotQA direct model_calls must equal one prompt")
        if record.transcript:
            raise ValueError("HotpotQA direct transcript must be empty")
        if record.tool_steps != 0:
            raise ValueError("HotpotQA direct tool_steps must be zero")
        if record.context_paragraph_exposures != len(context):
            raise ValueError(
                "HotpotQA direct context exposure must equal all frozen task paragraphs"
            )
        return

    if record.variant != "react":
        raise ValueError("HotpotQA completed task variant is invalid")
    variant = experiment.payload["variants"]["react"]
    titles = [str(paragraph[0]) for paragraph in context]
    expected_hashes: list[str] = []
    transcript_prefix: list[dict[str, Any]] = []
    search_steps = 0
    exposures = 0
    for index, item in enumerate(record.transcript):
        if item.get("step") != index:
            raise ValueError("HotpotQA ReAct transcript steps are not contiguous")
        prompt = str(variant["prompt_template"]).format(
            max_steps=int(variant["max_steps"]),
            question=task["question"],
            titles=json.dumps(titles, ensure_ascii=False, separators=(",", ":")),
            transcript=json.dumps(
                transcript_prefix,
                ensure_ascii=False,
                separators=(",", ":"),
            ),
        )
        expected_hashes.append(_sha256(prompt.encode("utf-8")))
        action = item.get("action")
        rationale = item.get("action_rationale")
        if not isinstance(rationale, str) or not rationale.strip() or len(rationale) > 240:
            raise ValueError("HotpotQA ReAct rationale is invalid")
        if action == "search":
            if set(item) != {
                "step",
                "action",
                "query",
                "action_rationale",
                "observation",
            }:
                raise ValueError("HotpotQA ReAct search transcript fields are invalid")
            query = item.get("query")
            if not isinstance(query, str) or not query.strip():
                raise ValueError("HotpotQA ReAct search query is invalid")
            expected_observation = deterministic_context_search(
                query=query,
                context=context,
                top_k=int(variant["search_top_k"]),
            )
            if item.get("observation") != expected_observation:
                raise ValueError(
                    "HotpotQA ReAct observation does not match frozen context search"
                )
            search_steps += 1
            exposures += len(expected_observation)
            normalized_item = {
                "step": index,
                "action": "search",
                "query": query,
                "action_rationale": rationale,
                "observation": expected_observation,
            }
        elif action == "finish":
            if set(item) != {"step", "action", "answer", "action_rationale"}:
                raise ValueError("HotpotQA ReAct finish transcript fields are invalid")
            if index != len(record.transcript) - 1:
                raise ValueError("HotpotQA ReAct finish action must be final")
            answer = item.get("answer")
            if not isinstance(answer, str) or not answer.strip():
                raise ValueError("HotpotQA ReAct finish answer is invalid")
            if record.answer != answer or record.answer_basis != rationale:
                raise ValueError("HotpotQA ReAct final answer binding mismatch")
            normalized_item = {
                "step": index,
                "action": "finish",
                "answer": answer,
                "action_rationale": rationale,
            }
        else:
            raise ValueError("HotpotQA ReAct transcript action is invalid")
        transcript_prefix.append(normalized_item)
    if not record.transcript or record.transcript[-1].get("action") != "finish":
        raise ValueError("HotpotQA completed ReAct transcript must end with finish")
    if record.model_calls != len(record.transcript):
        raise ValueError("HotpotQA ReAct model_calls must equal transcript actions")
    if record.prompt_sha256 != tuple(expected_hashes):
        raise ValueError("HotpotQA ReAct prompt hash does not match the transcript")
    if record.tool_steps != search_steps:
        raise ValueError("HotpotQA ReAct tool_steps must equal search actions")
    if record.context_paragraph_exposures != exposures:
        raise ValueError(
            "HotpotQA ReAct context exposure must equal search observations"
        )


def _record_payload(record: HotpotQATaskExecution) -> dict[str, Any]:
    payload = asdict(record)
    payload["prompt_sha256"] = list(record.prompt_sha256)
    payload["response_sha256"] = list(record.response_sha256)
    payload["provider_request_ids"] = list(record.provider_request_ids)
    payload["transcript"] = list(record.transcript)
    return payload


def _usage_summary(
    *,
    budget: Mapping[str, Any],
    direct_records: Sequence[HotpotQATaskExecution],
    react_records: Sequence[HotpotQATaskExecution],
) -> dict[str, Any]:
    all_records = [*direct_records, *react_records]
    usage_telemetry_complete = bool(all_records) and all(
        record.status == "completed"
        and record.model_calls > 0
        and record.provider_attempts >= record.model_calls
        and len(record.prompt_sha256) == record.model_calls
        and len(record.response_sha256) == record.model_calls
        and len(record.provider_request_ids) == record.model_calls
        and all(record.provider_request_ids)
        and record.input_tokens >= 0
        and record.output_tokens >= 0
        and record.estimated_cost_usd >= 0
        for record in all_records
    )
    total_incremental_cost = sum(
        record.estimated_cost_usd for record in all_records
    )
    return {
        "cost_accounting_mode": budget["cost_accounting_mode"],
        "usage_telemetry_complete": usage_telemetry_complete,
        "model_calls": sum(record.model_calls for record in all_records),
        "provider_attempts": sum(record.provider_attempts for record in all_records),
        "tool_steps": sum(record.tool_steps for record in all_records),
        "input_tokens": sum(record.input_tokens for record in all_records),
        "output_tokens": sum(record.output_tokens for record in all_records),
        "direct_context_paragraph_exposures": sum(
            record.context_paragraph_exposures for record in direct_records
        ),
        "react_context_paragraph_exposures": sum(
            record.context_paragraph_exposures for record in react_records
        ),
        "estimated_cost_usd": total_incremental_cost,
        "incremental_cash_cost_usd": total_incremental_cost,
    }


def _usage(
    response: ModelResponse,
) -> tuple[int, int, float, str | None, str | None]:
    if response.usage is None:
        return 0, 0, 0.0, None, "missing_usage_telemetry"
    if not response.usage.request_id:
        return 0, 0, 0.0, None, "missing_provider_request_id"
    cost = response.usage.provider_reported_cost_usd
    if cost is None:
        cost = response.usage.configured_token_rate_estimate_usd
    if cost is None:
        return (
            response.usage.input_tokens,
            response.usage.output_tokens,
            0.0,
            response.usage.request_id,
            "unknown_cost_telemetry",
        )
    return (
        response.usage.input_tokens,
        response.usage.output_tokens,
        float(cost),
        response.usage.request_id,
        None,
    )


def _structured_output_is_valid(
    output: object,
    schema: Mapping[str, Any],
) -> bool:
    if not isinstance(output, Mapping):
        return False
    properties = schema.get("properties")
    required = schema.get("required")
    if not isinstance(properties, Mapping) or not isinstance(required, list):
        return False
    expected = {str(item) for item in required}
    observed = {str(item) for item in output}
    if not expected <= observed:
        return False
    if schema.get("additionalProperties") is False and observed - set(properties):
        return False
    for key, value in output.items():
        rule = properties.get(key)
        if not isinstance(rule, Mapping):
            return False
        if rule.get("type") == "string":
            if not isinstance(value, str):
                return False
            if len(value) < int(rule.get("minLength", 0)):
                return False
            if "maxLength" in rule and len(value) > int(rule["maxLength"]):
                return False
        allowed = rule.get("enum")
        if isinstance(allowed, list) and value not in allowed:
            return False
    return True


def _route_matches(request: HotpotQAExperimentRequest, driver: HotpotQAModelDriver) -> None:
    route = request.payload["model_route"]
    observed = {
        "model": str(getattr(driver, "model", "")),
        "api_style": str(getattr(driver, "api_style", "")).lower(),
        "reasoning_effort": str(getattr(driver, "reasoning_effort", "")).lower(),
    }
    for key, value in observed.items():
        if value != str(route.get(key) or "").lower():
            raise ValueError(f"HotpotQA driver {key} does not match the frozen route")


def _model_call(
    *,
    driver: HotpotQAModelDriver,
    experiment: HotpotQAExperimentRequest,
    task_id: str,
    variant: str,
    step: int,
    prompt: str,
    schema: dict[str, Any],
    attempt_budget_guard: Callable[[int, float, bool], str | None] | None = None,
) -> ModelResponse:
    route = experiment.payload["model_route"]
    model_request = ModelRequest(
        request_id=f"{experiment.request_id}:{task_id}:{variant}:{step}",
        agent_id=f"hotpotqa-{variant}",
        prompt=prompt,
        output_schema=schema,
        timeout_seconds=float(
            experiment.payload["budget"]["per_call_timeout_seconds"]
        ),
        no_content_log=True,
        metadata={
            "experiment_request_id": experiment.request_id,
            "task_id": task_id,
            "variant": variant,
            "step": step,
            "prompt_sha256": _sha256(prompt.encode("utf-8")),
        },
    )
    retry_policy = experiment.payload["retry_policy"]
    maximum_attempts = int(
        retry_policy["max_provider_attempts_per_logical_call"]
    )
    retryable_errors = {
        str(item) for item in retry_policy["retryable_error_types"]
    }
    attempts = 0
    retry_errors: list[str] = []
    while attempts < maximum_attempts:
        if attempt_budget_guard is not None:
            budget_failure = attempt_budget_guard(attempts, 0.0, True)
            if budget_failure:
                return ModelResponse(
                    status="failed",
                    provider=str(route["provider"]),
                    model=str(route["model"]),
                    error_type=budget_failure,
                    metadata={
                        "provider_attempts": attempts,
                        "retry_error_types": tuple(retry_errors),
                    },
                )
        attempts += 1
        try:
            response = driver.generate_json(model_request)
        except Exception as exc:
            response = ModelResponse(
                status="failed",
                provider=str(route["provider"]),
                model=str(route["model"]),
                error_type=f"driver_exception_{type(exc).__name__}",
            )
        if (
            response.provider != str(route["provider"])
            or response.model != str(route["model"])
        ):
            response = ModelResponse(
                status="failed",
                provider=str(route["provider"]),
                model=str(route["model"]),
                error_type="provider_route_mismatch",
            )
        elif response.status == "completed" and not _structured_output_is_valid(
            response.output,
            schema,
        ):
            response = ModelResponse(
                status="failed",
                provider=str(route["provider"]),
                model=str(route["model"]),
                error_type="invalid_structured_output",
                usage=response.usage,
            )
        error_type = str(response.error_type or "")
        should_retry = (
            response.status != "completed"
            and error_type in retryable_errors
            and attempts < maximum_attempts
        )
        if should_retry:
            retry_errors.append(error_type)
            continue
        return replace(
            response,
            metadata={
                **response.metadata,
                "provider_attempts": attempts,
                "retry_error_types": tuple(retry_errors),
            },
        )
    raise AssertionError("HotpotQA provider attempt loop exhausted unexpectedly")


def _provider_attempts(response: ModelResponse) -> int:
    value = response.metadata.get("provider_attempts")
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError("HotpotQA model response lacks provider attempt accounting")
    return value


_DIRECT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "answer": {"type": "string", "minLength": 1, "maxLength": 500},
        "answer_basis": {"type": "string", "minLength": 1, "maxLength": 500},
    },
    "required": ["answer", "answer_basis"],
    "additionalProperties": False,
}


_REACT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "action": {"type": "string", "enum": ["search", "finish"]},
        "query": {"type": "string", "maxLength": 400},
        "answer": {"type": "string", "maxLength": 500},
        "action_rationale": {"type": "string", "minLength": 1, "maxLength": 240},
    },
    "required": ["action", "query", "answer", "action_rationale"],
    "additionalProperties": False,
}


def _direct_task(
    *,
    experiment: HotpotQAExperimentRequest,
    driver: HotpotQAModelDriver,
    task: dict[str, Any],
    clock: Callable[[], float],
    budget_guard: Callable[[int, float, bool], str | None],
) -> HotpotQATaskExecution:
    started = clock()
    context = json.dumps(task["context"], ensure_ascii=False, separators=(",", ":"))
    prompt = str(experiment.payload["variants"]["direct"]["prompt_template"]).format(
        question=task["question"],
        context=context,
    )
    response = _model_call(
        driver=driver,
        experiment=experiment,
        task_id=str(task["id"]),
        variant="direct",
        step=0,
        prompt=prompt,
        schema=_DIRECT_SCHEMA,
        attempt_budget_guard=budget_guard,
    )
    provider_attempts = _provider_attempts(response)
    input_tokens, output_tokens, cost, provider_id, usage_error = _usage(response)
    output = response.output or {}
    response_hashes = (
        (_sha256(_canonical_bytes(response.output)),)
        if response.output is not None
        else ()
    )
    answer = str(output.get("answer") or "").strip()
    basis = str(output.get("answer_basis") or "").strip()
    complete = response.status == "completed" and not usage_error and bool(answer and basis)
    failure = (
        None
        if complete
        else response.error_type
        or usage_error
        or "invalid_direct_output"
    )
    return HotpotQATaskExecution(
        task_id=str(task["id"]),
        variant="direct",
        status="completed" if complete else response.status if response.status != "completed" else "failed",
        answer=answer if complete else "",
        answer_basis=basis if complete else "",
        prompt_sha256=(_sha256(prompt.encode("utf-8")),),
        response_sha256=response_hashes,
        provider_request_ids=(provider_id,) if provider_id else (),
        model_calls=1,
        provider_attempts=provider_attempts,
        tool_steps=0,
        latency_seconds=max(0.0, clock() - started),
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        context_paragraph_exposures=len(task["context"]),
        estimated_cost_usd=cost,
        failure_kind=failure,
        transcript=(),
    )


def _react_task(
    *,
    experiment: HotpotQAExperimentRequest,
    driver: HotpotQAModelDriver,
    task: dict[str, Any],
    clock: Callable[[], float],
    budget_guard: Callable[[int, float, bool], str | None],
) -> HotpotQATaskExecution:
    started = clock()
    variant = experiment.payload["variants"]["react"]
    max_steps = int(variant["max_steps"])
    top_k = int(variant["search_top_k"])
    titles = [str(paragraph[0]) for paragraph in task["context"]]
    transcript: list[dict[str, Any]] = []
    prompt_hashes: list[str] = []
    response_hashes: list[str] = []
    provider_ids: list[str] = []
    provider_attempts = 0
    input_tokens = 0
    output_tokens = 0
    context_paragraph_exposures = 0
    cost = 0.0
    failure: str | None = None
    status = "failed"
    answer = ""
    basis = ""
    for step in range(max_steps):
        budget_failure = budget_guard(provider_attempts, cost, True)
        if budget_failure:
            status = "partial"
            failure = budget_failure
            break
        prompt = str(variant["prompt_template"]).format(
            max_steps=max_steps,
            question=task["question"],
            titles=json.dumps(titles, ensure_ascii=False, separators=(",", ":")),
            transcript=json.dumps(transcript, ensure_ascii=False, separators=(",", ":")),
        )
        prompt_hashes.append(_sha256(prompt.encode("utf-8")))
        response = _model_call(
            driver=driver,
            experiment=experiment,
            task_id=str(task["id"]),
            variant="react",
            step=step,
            prompt=prompt,
            schema=_REACT_SCHEMA,
            attempt_budget_guard=lambda attempts, attempt_cost, before: budget_guard(
                provider_attempts + attempts,
                cost + attempt_cost,
                before,
            ),
        )
        provider_attempts += _provider_attempts(response)
        if response.output is not None:
            response_hashes.append(_sha256(_canonical_bytes(response.output)))
        used_input, used_output, used_cost, provider_id, usage_error = _usage(response)
        input_tokens += used_input
        output_tokens += used_output
        cost += used_cost
        if provider_id:
            provider_ids.append(provider_id)
        budget_failure = budget_guard(provider_attempts, cost, False)
        if budget_failure:
            status = "partial"
            failure = budget_failure
            break
        if response.status != "completed":
            status = response.status
            failure = response.error_type or f"react_{response.status}"
            break
        if usage_error:
            status = "failed"
            failure = usage_error
            break
        output = response.output or {}
        action = str(output.get("action") or "").strip().lower()
        query = str(output.get("query") or "").strip()
        candidate_answer = str(output.get("answer") or "").strip()
        rationale = str(output.get("action_rationale") or "").strip()
        if action == "search" and query:
            observation = deterministic_context_search(
                query=query,
                context=task["context"],
                top_k=top_k,
            )
            context_paragraph_exposures += len(observation)
            transcript.append(
                {
                    "step": step,
                    "action": "search",
                    "query": query,
                    "action_rationale": rationale,
                    "observation": observation,
                }
            )
            continue
        if action == "finish" and candidate_answer:
            transcript.append(
                {
                    "step": step,
                    "action": "finish",
                    "answer": candidate_answer,
                    "action_rationale": rationale,
                }
            )
            answer = candidate_answer
            basis = rationale
            status = "completed"
            break
        failure = "invalid_react_action"
        status = "failed"
        break
    else:
        failure = "max_steps_exhausted"
    return HotpotQATaskExecution(
        task_id=str(task["id"]),
        variant="react",
        status=status,
        answer=answer if status == "completed" else "",
        answer_basis=basis if status == "completed" else "",
        prompt_sha256=tuple(prompt_hashes),
        response_sha256=tuple(response_hashes),
        provider_request_ids=tuple(provider_ids),
        model_calls=len(prompt_hashes),
        provider_attempts=provider_attempts,
        tool_steps=sum(item["action"] == "search" for item in transcript),
        latency_seconds=max(0.0, clock() - started),
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        context_paragraph_exposures=context_paragraph_exposures,
        estimated_cost_usd=cost,
        failure_kind=failure,
        transcript=tuple(transcript),
    )


def execute_hotpotqa_request(
    *,
    request_path: Path,
    output_dir: Path,
    driver: HotpotQAModelDriver,
    clock: Callable[[], float] = time.monotonic,
) -> HotpotQAExecution:
    experiment = load_hotpotqa_experiment_request(request_path)
    _route_matches(experiment, driver)
    output_dir = Path(output_dir)
    try:
        health = driver.healthcheck()
    except Exception as exc:
        route = experiment.payload["model_route"]
        health = ProviderHealth(
            provider=str(route["provider"]),
            model=str(route["model"]),
            status="unavailable",
            checked_at=datetime.now(UTC).isoformat(),
            error_type=f"provider_health_exception_{type(exc).__name__}",
        )
    if health.provider != experiment.payload["model_route"]["provider"] or health.model != experiment.payload["model_route"]["model"]:
        raise ValueError("HotpotQA provider health does not match the frozen route")
    blocked = health.status not in {"available", "configured"}
    benchmark = load_hotpotqa_model_execution_benchmark(
        experiment.benchmark_manifest_path
    )
    tasks = [] if blocked else _load_jsonl(benchmark.tasks_path)
    direct_records: list[HotpotQATaskExecution] = []
    react_records: list[HotpotQATaskExecution] = []
    run_started = clock()
    budget = experiment.payload["budget"]
    maximum_cost = float(budget["max_cost_usd"])
    maximum_calls = int(budget["max_model_calls"])
    timeout_seconds = float(budget["timeout_seconds"])
    budget_failure: str | None = None

    def check_budget(
        pending_calls: int = 0,
        pending_cost: float = 0.0,
        before_model_call: bool = False,
    ) -> str | None:
        records = [*direct_records, *react_records]
        observed_cost = sum(record.estimated_cost_usd for record in records)
        if observed_cost + pending_cost > maximum_cost:
            return "cost_budget_exceeded"
        calls = sum(record.provider_attempts for record in records) + pending_calls
        if calls > maximum_calls or (before_model_call and calls >= maximum_calls):
            return "model_call_budget_exhausted"
        if clock() - run_started >= timeout_seconds:
            return "total_timeout_exceeded"
        return None

    if not blocked:
        for task in tasks:
            budget_failure = check_budget(before_model_call=True)
            if budget_failure:
                break
            direct_records.append(
                _direct_task(
                    experiment=experiment,
                    driver=driver,
                    task=task,
                    clock=clock,
                    budget_guard=check_budget,
                )
            )
            budget_failure = check_budget(before_model_call=True)
            if budget_failure:
                break
            react_records.append(
                _react_task(
                    experiment=experiment,
                    driver=driver,
                    task=task,
                    clock=clock,
                    budget_guard=check_budget,
                )
            )
            budget_failure = check_budget(before_model_call=False)
            if budget_failure:
                break
    all_records = [*direct_records, *react_records]
    if blocked:
        status = "blocked"
        failure_kind = health.error_type or f"provider_health_{health.status}"
    elif budget_failure:
        status = "partial"
        failure_kind = budget_failure
    elif all(record.status == "completed" for record in all_records) and len(all_records) == 100:
        status = "completed"
        failure_kind = None
    else:
        status = "partial"
        failure_kind = "incomplete_paired_execution"
    direct_content = _jsonl_bytes([_record_payload(record) for record in direct_records])
    react_content = _jsonl_bytes([_record_payload(record) for record in react_records])
    direct_path = output_dir / "direct.jsonl"
    react_path = output_dir / "react.jsonl"
    _write_immutable(direct_path, direct_content)
    _write_immutable(react_path, react_content)
    bundle_root = output_dir.resolve().parent
    request_resolved = Path(request_path).resolve()
    if not request_resolved.is_relative_to(bundle_root):
        raise ValueError("HotpotQA request must be inside the execution bundle root")
    request_relative = os.path.relpath(request_resolved, output_dir.resolve())
    payload: dict[str, Any] = {
        "schema_version": 2,
        "experiment_type": "hotpotqa_direct_vs_capped_react",
        "request_path": request_relative,
        "request_id": experiment.request_id,
        "request_sha256": experiment.request_sha256,
        "benchmark_sha256": experiment.benchmark_manifest_sha256,
        "topic_id": experiment.payload["topic_id"],
        "hypothesis_id": experiment.payload["hypothesis_id"],
        "hypothesis_statement": experiment.payload["hypothesis_statement"],
        "model_route": experiment.payload["model_route"],
        "workload_ids": list(experiment.workload_ids),
        "status": status,
        "failure_kind": failure_kind,
        "gold_read_during_execution": False,
        "artifacts": {
            "direct": _artifact_spec("direct.jsonl", direct_content, len(direct_records)),
            "react": _artifact_spec("react.jsonl", react_content, len(react_records)),
        },
        "usage": _usage_summary(
            budget=budget,
            direct_records=direct_records,
            react_records=react_records,
        ),
    }
    manifest_content = (
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")
    manifest_path = output_dir / "manifest.json"
    _write_immutable(manifest_path, manifest_content)
    return HotpotQAExecution(
        manifest_path=manifest_path,
        manifest_sha256=_sha256(manifest_content),
        status=status,
        failure_kind=failure_kind,
        direct_records=tuple(direct_records),
        react_records=tuple(react_records),
        payload=payload,
    )


def load_hotpotqa_execution(manifest_path: Path) -> HotpotQAExecution:
    manifest_input = Path(manifest_path)
    manifest_path = _verified_regular_file(
        manifest_input,
        root=manifest_input.parent.parent,
        label="execution manifest",
        root_label="frozen bundle root",
    )
    manifest_content = manifest_path.read_bytes()
    try:
        payload = json.loads(manifest_content)
    except json.JSONDecodeError as exc:
        raise ValueError("HotpotQA execution manifest is invalid JSON") from exc
    if not isinstance(payload, dict):
        raise ValueError("HotpotQA execution manifest must be an object")
    if payload.get("schema_version") != 2:
        raise ValueError("HotpotQA execution manifest schema version is unsupported")
    status = str(payload.get("status") or "")
    strict_completed = status == "completed"
    request_relative = Path(str(payload.get("request_path") or ""))
    if request_relative.is_absolute():
        raise ValueError("HotpotQA execution request path must be portable")
    request_path = _verified_regular_file(
        manifest_path.parent / request_relative,
        root=manifest_path.parent.parent,
        label="execution request",
        root_label="frozen bundle root",
    )
    experiment = load_hotpotqa_experiment_request(request_path)
    if payload.get("request_id") != experiment.request_id or payload.get("request_sha256") != experiment.request_sha256:
        raise ValueError("HotpotQA execution request binding mismatch")
    if payload.get("benchmark_sha256") != experiment.benchmark_manifest_sha256:
        raise ValueError("HotpotQA execution benchmark binding mismatch")
    if tuple(payload.get("workload_ids") or ()) != experiment.workload_ids:
        raise ValueError("HotpotQA execution workload binding mismatch")
    artifacts = payload.get("artifacts")
    if not isinstance(artifacts, dict):
        raise ValueError("HotpotQA execution artifacts are missing")
    loaded: dict[str, tuple[HotpotQATaskExecution, ...]] = {}
    for name, variant in (("direct", "direct"), ("react", "react")):
        spec = artifacts.get(name)
        if not isinstance(spec, dict):
            raise ValueError(f"HotpotQA {name} execution artifact is missing")
        relative = Path(str(spec.get("file") or ""))
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError(f"HotpotQA {name} execution artifact path is invalid")
        path = _verified_regular_file(
            manifest_path.parent / relative,
            root=manifest_path.parent,
            label=f"{name} execution artifact",
            root_label="execution root",
        )
        content = path.read_bytes()
        if _sha256(content) != str(spec.get("sha256") or ""):
            raise ValueError(f"HotpotQA {name} execution artifact SHA-256 mismatch")
        if len(content) != int(spec.get("size_bytes") or -1):
            raise ValueError(f"HotpotQA {name} execution artifact size mismatch")
        rows = _load_jsonl(path)
        if len(rows) != int(spec.get("record_count") or -1):
            raise ValueError(f"HotpotQA {name} execution artifact count mismatch")
        records = tuple(
            _task_record(row, strict_completed=strict_completed) for row in rows
        )
        if any(record.variant != variant for record in records):
            raise ValueError(f"HotpotQA {name} execution variant mismatch")
        loaded[name] = records
    direct = loaded["direct"]
    react = loaded["react"]
    observed_usage = payload.get("usage")
    if strict_completed and (
        not isinstance(observed_usage, dict)
        or observed_usage.get("usage_telemetry_complete") is not True
    ):
        raise ValueError(
            "HotpotQA completed manifest requires usage_telemetry_complete=true"
        )
    expected_usage = _usage_summary(
        budget=experiment.payload["budget"],
        direct_records=direct,
        react_records=react,
    )
    if observed_usage != expected_usage:
        raise ValueError("HotpotQA execution usage aggregate mismatch")
    if strict_completed:
        direct_ids = tuple(record.task_id for record in direct)
        react_ids = tuple(record.task_id for record in react)
        if direct_ids != experiment.workload_ids or react_ids != experiment.workload_ids:
            raise ValueError("HotpotQA completed execution is not exactly paired")
        if any(record.status != "completed" for record in (*direct, *react)):
            raise ValueError("HotpotQA completed execution contains failed tasks")
        benchmark = load_hotpotqa_model_execution_benchmark(
            experiment.benchmark_manifest_path
        )
        task_rows = _load_jsonl(benchmark.tasks_path)
        tasks_by_id = {str(task.get("id") or ""): task for task in task_rows}
        if set(tasks_by_id) != set(experiment.workload_ids):
            raise ValueError("HotpotQA frozen task identities do not match the request")
        for record in (*direct, *react):
            task = tasks_by_id.get(record.task_id)
            if task is None:
                raise ValueError("HotpotQA completed task is absent from frozen workload")
            _validate_completed_record(
                record=record,
                experiment=experiment,
                task=task,
            )
        provider_ids = [
            request_id
            for record in (*direct, *react)
            for request_id in record.provider_request_ids
        ]
        if len(set(provider_ids)) != len(provider_ids):
            raise ValueError(
                "HotpotQA completed execution provider request IDs are duplicated"
            )
    return HotpotQAExecution(
        manifest_path=manifest_path,
        manifest_sha256=_sha256(manifest_content),
        status=status,
        failure_kind=(str(payload["failure_kind"]) if payload.get("failure_kind") else None),
        direct_records=direct,
        react_records=react,
        payload=payload,
    )


def evaluate_hotpotqa_execution(
    *,
    execution_manifest_path: Path,
    output_path: Path,
) -> HotpotQAEvaluation:
    execution = load_hotpotqa_execution(execution_manifest_path)
    if execution.status != "completed":
        raise ValueError("HotpotQA execution is not complete and cannot be evaluated")
    request_path = (
        execution.manifest_path.parent / Path(execution.payload["request_path"])
    ).resolve()
    experiment = load_hotpotqa_experiment_request(request_path)
    benchmark = load_frozen_hotpotqa_benchmark(experiment.benchmark_manifest_path)
    gold_rows = _load_jsonl(benchmark.gold_path)
    references = [
        AnswerRecord(task_id=str(row["id"]), answer=str(row["answer"]))
        for row in gold_rows
    ]
    direct = [AnswerRecord(task_id=row.task_id, answer=row.answer) for row in execution.direct_records]
    react = [AnswerRecord(task_id=row.task_id, answer=row.answer) for row in execution.react_records]
    aggregate = aggregate_paired_results(references, direct, react)
    identity = experiment.payload["evaluator"]["identity"]
    bootstrap = identity.get("bootstrap") if isinstance(identity.get("bootstrap"), dict) else {}
    seed = int(identity.get("seed", bootstrap.get("seed", 20260824)))
    resample_count = int(
        identity.get("resample_count", bootstrap.get("resamples", 2000))
    )
    confidence = paired_bootstrap_ci(
        aggregate.per_task,
        seed=seed,
        resample_count=resample_count,
    )
    metrics = {
        "direct_exact_match": aggregate.direct_em,
        "direct_answer_f1": aggregate.direct_f1,
        "react_exact_match": aggregate.react_em,
        "react_answer_f1": aggregate.react_f1,
        "react_exact_match_delta": aggregate.paired_em_delta,
        "react_answer_f1_delta": aggregate.paired_f1_delta,
    }
    falsified = (
        aggregate.paired_f1_delta <= 0.0 or aggregate.paired_em_delta <= 0.0
    )
    payload: dict[str, Any] = {
        "schema_version": 1,
        "status": "measured",
        "experiment_type": "hotpotqa_direct_vs_capped_react",
        "request_id": experiment.request_id,
        "request_sha256": experiment.request_sha256,
        "execution_sha256": execution.manifest_sha256,
        "benchmark_sha256": experiment.benchmark_manifest_sha256,
        "evaluator_sha256": experiment.evaluator_sha256,
        "topic_id": experiment.payload["topic_id"],
        "hypothesis_id": experiment.payload["hypothesis_id"],
        "hypothesis_statement": experiment.payload["hypothesis_statement"],
        "workload_ids": list(aggregate.task_ids),
        "metrics": metrics,
        "paired_bootstrap_95_ci": {
            "exact_match_delta": asdict(confidence.em),
            "answer_f1_delta": asdict(confidence.f1),
            "seed": seed,
            "resample_count": resample_count,
        },
        "falsification_rule": experiment.payload["falsification_rule"],
        "falsified": falsified,
        "per_task": [asdict(row) for row in aggregate.per_task],
    }
    content = (
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")
    output_path = Path(output_path)
    _write_immutable(output_path, content)
    return HotpotQAEvaluation(
        result_path=output_path,
        result_sha256=_sha256(content),
        status="measured",
        metrics=metrics,
        falsified=falsified,
        payload=payload,
    )
