from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from getinfo.experiments.environment_identity import (
    capture_hotpotqa_production_environment_identity,
    validate_hotpotqa_production_environment_identity,
)
from getinfo.experiments.hotpotqa_benchmark import (
    FixtureHotpotQAEvidence,
    FrozenHotpotQABenchmark,
    load_frozen_hotpotqa_benchmark,
    load_hotpotqa_model_execution_benchmark,
)
from getinfo.experiments.hotpotqa_metrics import validate_evaluator_identity_payload

REQUEST_SCHEMA_VERSION = 2
COST_ACCOUNTING_MODE = "subscription_quota_zero_incremental_usd"
DEFAULT_PRODUCTION_REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_PRODUCTION_DEPENDENCY_LOCK = "requirements-production.lock"
HOTPOTQA_RETRYABLE_PROVIDER_ERRORS = (
    "timeout",
    "network_error",
    "http_408",
    "http_429",
    "http_500",
    "http_502",
    "http_503",
    "http_504",
)
HOTPOTQA_MAX_PROVIDER_ATTEMPTS_PER_LOGICAL_CALL = 2

DIRECT_PROMPT_TEMPLATE = """Answer one HotpotQA question using only the supplied candidate context.
Return a JSON object with `answer` and a short `answer_basis`. Do not mention or infer
hidden gold answers or supporting-fact annotations. The answer must be concise.

Question:
{question}

Candidate context:
{context}
"""


REACT_PROMPT_TEMPLATE = """Act as a bounded ReAct question-answering controller.
You may inspect only the supplied paragraph titles and evidence returned by the local
search tool. Return one JSON action per step: either `search` with a focused query, or
`finish` with a concise answer. Every action must include a nonempty `action_rationale`
of at most 240 characters. It is only an observable evidence/decision summary, never hidden chain-of-thought or private reasoning. Do not request hidden gold answers or
supporting facts. You have at most {max_steps} total steps.

Question:
{question}

Available paragraph titles:
{titles}

Prior action/observation transcript:
{transcript}
"""


def _comparison_contract() -> dict[str, object]:
    return {
        "same_model": True,
        "same_reasoning_effort": True,
        "same_frozen_context_corpus": True,
        "same_context_exposure": False,
        "gold_visible_to_model": False,
        "paired_by_task_id": True,
        "interpretation": (
            "system_level_direct_once_vs_capped_react_not_compute_matched_"
            "causal_estimate"
        ),
        "call_token_context_budgets_differ": True,
        "measured_resource_differences_required_in_reporting": [
            "model_calls",
            "provider_attempts",
            "input_tokens",
            "output_tokens",
            "context_paragraph_exposures",
        ],
        "variant_count": 2,
        "third_variant_allowed": False,
    }


def hotpotqa_retry_policy() -> dict[str, object]:
    return {
        "max_provider_attempts_per_logical_call": (
            HOTPOTQA_MAX_PROVIDER_ATTEMPTS_PER_LOGICAL_CALL
        ),
        "retryable_error_types": list(HOTPOTQA_RETRYABLE_PROVIDER_ERRORS),
    }


def hotpotqa_retryable_http_statuses() -> tuple[int, ...]:
    return tuple(
        int(error_type.removeprefix("http_"))
        for error_type in HOTPOTQA_RETRYABLE_PROVIDER_ERRORS
        if error_type.startswith("http_")
    )


def _canonical_bytes(value: object) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _sha256(value: object) -> str:
    content = value if isinstance(value, bytes) else _canonical_bytes(value)
    return hashlib.sha256(content).hexdigest()


def _required(value: str, name: str) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise ValueError(f"{name} is required")
    return normalized


def _positive_int(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{name} must be a positive integer")
    return value


@dataclass(frozen=True)
class HotpotQAModelRoute:
    provider: str = "cpa_chatgpt"
    model: str = "gpt-5.6-sol"
    reasoning_effort: str = "xhigh"
    api_style: str = "responses"

    def __post_init__(self) -> None:
        provider = _required(self.provider, "provider")
        model = _required(self.model, "model")
        effort = _required(self.reasoning_effort, "reasoning_effort").lower()
        api_style = _required(self.api_style, "api_style").lower()
        if provider != "cpa_chatgpt":
            raise ValueError("HotpotQA golden experiment requires cpa_chatgpt")
        if model != "gpt-5.6-sol":
            raise ValueError("HotpotQA golden experiment requires gpt-5.6-sol")
        if effort != "xhigh":
            raise ValueError("HotpotQA golden experiment requires xhigh reasoning")
        if api_style != "responses":
            raise ValueError("HotpotQA golden experiment requires the pinned responses API")
        object.__setattr__(self, "provider", provider)
        object.__setattr__(self, "model", model)
        object.__setattr__(self, "reasoning_effort", effort)
        object.__setattr__(self, "api_style", api_style)

    @property
    def payload(self) -> dict[str, str]:
        return {
            "provider": self.provider,
            "model": self.model,
            "reasoning_effort": self.reasoning_effort,
            "api_style": self.api_style,
        }

    @property
    def sha256(self) -> str:
        return _sha256(self.payload)


@dataclass(frozen=True)
class HotpotQAExperimentRequest:
    request_path: Path
    request_id: str
    request_sha256: str
    benchmark_manifest_path: Path
    benchmark_manifest_sha256: str
    evaluator_sha256: str
    workload_ids: tuple[str, ...]
    external_live_promotion_allowed: bool
    payload: dict[str, Any]


def _compile_hotpotqa_experiment_request(
    *,
    benchmark: FrozenHotpotQABenchmark,
    output_path: Path,
    contract_run_id: str,
    topic_id: str,
    hypothesis_id: str,
    hypothesis_statement: str,
    evaluator_identity: dict[str, Any],
    expected_evidence: dict[str, object],
    expected_external_live_promotion_allowed: bool,
    production_environment_identity: dict[str, object] | None = None,
    route: HotpotQAModelRoute | None = None,
    max_react_steps: int = 5,
    search_top_k: int = 3,
    max_cost_usd: float = 0.0,
    max_model_calls: int | None = None,
    timeout_seconds: int = 600,
    per_call_timeout_seconds: int = 180,
) -> HotpotQAExperimentRequest:
    if benchmark.evidence != expected_evidence:
        raise ValueError("HotpotQA benchmark evidence does not match the compiler class")
    if (
        benchmark.external_live_promotion_allowed
        is not expected_external_live_promotion_allowed
    ):
        raise ValueError("HotpotQA benchmark promotion policy mismatch")
    if len(benchmark.workload_ids) != 50:
        raise ValueError("HotpotQA golden experiment requires exactly 50 frozen tasks")
    if expected_external_live_promotion_allowed:
        if production_environment_identity is None:
            raise ValueError("HotpotQA production environment identity is required")
    elif production_environment_identity is not None:
        raise ValueError("fixture HotpotQA requests cannot claim a production environment")

    selected_route = route or HotpotQAModelRoute()
    if not isinstance(selected_route, HotpotQAModelRoute):
        raise TypeError("route must be HotpotQAModelRoute")
    validate_evaluator_identity_payload(evaluator_identity)
    if isinstance(max_react_steps, bool) or not 1 <= int(max_react_steps) <= 12:
        raise ValueError("max_react_steps must be between 1 and 12")
    if isinstance(search_top_k, bool) or not 1 <= int(search_top_k) <= 10:
        raise ValueError("search_top_k must be between 1 and 10")
    if float(max_cost_usd) != 0.0:
        raise ValueError(
            "max_cost_usd must be zero incremental cash cost for the subscription route"
        )
    computed_max_model_calls = 50 * (1 + int(max_react_steps))
    if max_model_calls is not None:
        computed_max_model_calls = _positive_int(max_model_calls, "max_model_calls")
    timeout_seconds = _positive_int(timeout_seconds, "timeout_seconds")
    per_call_timeout_seconds = _positive_int(
        per_call_timeout_seconds, "per_call_timeout_seconds"
    )
    if per_call_timeout_seconds > timeout_seconds:
        raise ValueError(
            "per_call_timeout_seconds must be no greater than timeout_seconds"
        )

    output_path = Path(output_path)
    benchmark_path = Path(benchmark.manifest_path)
    benchmark_uri = os.path.relpath(benchmark_path, output_path.parent)
    evaluator_sha256 = _sha256(evaluator_identity)
    route_payload = {**selected_route.payload, "sha256": selected_route.sha256}
    body: dict[str, Any] = {
        "schema_version": REQUEST_SCHEMA_VERSION,
        "experiment_type": "hotpotqa_direct_vs_capped_react",
        "contract_run_id": _required(contract_run_id, "contract_run_id"),
        "topic_id": _required(topic_id, "topic_id"),
        "hypothesis_id": _required(hypothesis_id, "hypothesis_id"),
        "hypothesis_statement": _required(
            hypothesis_statement, "hypothesis_statement"
        ),
        "evidence": expected_evidence,
        "benchmark": {
            "uri": benchmark_uri,
            "sha256": benchmark.manifest_sha256,
            "workload_ids": list(benchmark.workload_ids),
            "sample_size": len(benchmark.workload_ids),
        },
        "model_route": route_payload,
        "evaluator": {
            "identity": evaluator_identity,
            "sha256": evaluator_sha256,
        },
        "comparison_contract": _comparison_contract(),
        "retry_policy": hotpotqa_retry_policy(),
        "variants": {
            "direct": {
                "route_sha256": selected_route.sha256,
                "prompt_template": DIRECT_PROMPT_TEMPLATE,
                "prompt_template_sha256": _sha256(
                    DIRECT_PROMPT_TEMPLATE.encode("utf-8")
                ),
                "context_policy": "all_frozen_candidate_paragraphs_once",
                "tool_access": [],
            },
            "react": {
                "route_sha256": selected_route.sha256,
                "prompt_template": REACT_PROMPT_TEMPLATE,
                "prompt_template_sha256": _sha256(
                    REACT_PROMPT_TEMPLATE.encode("utf-8")
                ),
                "context_policy": "titles_then_local_search_observations",
                "tool_access": ["frozen_context_search"],
                "max_steps": int(max_react_steps),
                "search_top_k": int(search_top_k),
                "search_algorithm": "deterministic_token_overlap_v1",
            },
        },
        "metrics": [
            "answer_exact_match",
            "answer_f1",
            "model_calls",
            "provider_attempts",
            "tool_steps",
            "latency_seconds",
            "input_tokens",
            "output_tokens",
            "context_paragraph_exposures",
            "estimated_cost_usd",
            "failure_taxonomy",
        ],
        "falsification_rule": "react_answer_f1_delta<=0 or react_exact_match_delta<=0",
        "budget": {
            "max_cost_usd": 0.0,
            "cost_accounting_mode": COST_ACCOUNTING_MODE,
            "usage_telemetry_required": True,
            "timeout_seconds": timeout_seconds,
            "per_call_timeout_seconds": per_call_timeout_seconds,
            "max_model_calls": computed_max_model_calls,
        },
        "data_egress_policy": "public_questions_and_context_only_no_gold",
        "production_mutation_allowed": False,
    }
    if production_environment_identity is not None:
        body["production_environment"] = production_environment_identity
    request_sha256 = _sha256(body)
    request_id = f"hotpotqa-request-{request_sha256[:24]}"
    payload = {**body, "request_id": request_id, "request_sha256": request_sha256}
    encoded = (
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if output_path.exists():
        if output_path.read_bytes() != encoded:
            raise ValueError(
                f"immutable HotpotQA experiment request already differs: {output_path}"
            )
    else:
        temporary = output_path.with_name(output_path.name + ".tmp")
        temporary.write_bytes(encoded)
        temporary.replace(output_path)
    return HotpotQAExperimentRequest(
        request_path=output_path,
        request_id=request_id,
        request_sha256=request_sha256,
        benchmark_manifest_path=benchmark_path,
        benchmark_manifest_sha256=benchmark.manifest_sha256,
        evaluator_sha256=evaluator_sha256,
        workload_ids=benchmark.workload_ids,
        external_live_promotion_allowed=expected_external_live_promotion_allowed,
        payload=payload,
    )


def compile_hotpotqa_experiment_request(
    *,
    benchmark_manifest_path: Path,
    output_path: Path,
    contract_run_id: str,
    topic_id: str,
    hypothesis_id: str,
    hypothesis_statement: str,
    evaluator_identity: dict[str, Any],
    route: HotpotQAModelRoute | None = None,
    max_react_steps: int = 5,
    search_top_k: int = 3,
    max_cost_usd: float = 0.0,
    max_model_calls: int | None = None,
    timeout_seconds: int = 600,
    per_call_timeout_seconds: int = 180,
    repository_root: Path | None = None,
    dependency_lock_path: Path | None = None,
) -> HotpotQAExperimentRequest:
    benchmark = load_frozen_hotpotqa_benchmark(benchmark_manifest_path)
    if not benchmark.external_live_promotion_allowed:
        raise ValueError(
            "strict compiler requires a production-golden benchmark; fixture evidence "
            "cannot be promoted"
        )
    repository_root = Path(
        repository_root or DEFAULT_PRODUCTION_REPOSITORY_ROOT
    ).resolve()
    dependency_lock_path = Path(
        dependency_lock_path
        or repository_root / DEFAULT_PRODUCTION_DEPENDENCY_LOCK
    )
    output_path = Path(output_path)
    bundled_lock_path = output_path.parent / "environment" / "requirements-production.lock"
    production_environment = capture_hotpotqa_production_environment_identity(
        repository_root=repository_root,
        dependency_lock_path=dependency_lock_path,
        bundled_lock_path=bundled_lock_path,
    )
    lock_identity = dict(production_environment["python_dependency_lock"])
    lock_identity["uri"] = os.path.relpath(bundled_lock_path, output_path.parent)
    production_environment = {
        **production_environment,
        "python_dependency_lock": lock_identity,
    }
    return _compile_hotpotqa_experiment_request(
        benchmark=benchmark,
        output_path=output_path,
        contract_run_id=contract_run_id,
        topic_id=topic_id,
        hypothesis_id=hypothesis_id,
        hypothesis_statement=hypothesis_statement,
        evaluator_identity=evaluator_identity,
        expected_evidence=benchmark.evidence,
        expected_external_live_promotion_allowed=True,
        production_environment_identity=production_environment,
        route=route,
        max_react_steps=max_react_steps,
        search_top_k=search_top_k,
        max_cost_usd=max_cost_usd,
        max_model_calls=max_model_calls,
        timeout_seconds=timeout_seconds,
        per_call_timeout_seconds=per_call_timeout_seconds,
    )


def compile_hotpotqa_fixture_experiment_request(
    *,
    benchmark_manifest_path: Path,
    output_path: Path,
    contract_run_id: str,
    topic_id: str,
    hypothesis_id: str,
    hypothesis_statement: str,
    evaluator_identity: dict[str, Any],
    evidence: FixtureHotpotQAEvidence,
    route: HotpotQAModelRoute | None = None,
    max_react_steps: int = 5,
    search_top_k: int = 3,
    max_cost_usd: float = 0.0,
    max_model_calls: int | None = None,
    timeout_seconds: int = 600,
    per_call_timeout_seconds: int = 180,
) -> HotpotQAExperimentRequest:
    if not isinstance(evidence, FixtureHotpotQAEvidence):
        raise TypeError("fixture compiler requires FixtureHotpotQAEvidence")
    benchmark = load_frozen_hotpotqa_benchmark(benchmark_manifest_path)
    return _compile_hotpotqa_experiment_request(
        benchmark=benchmark,
        output_path=output_path,
        contract_run_id=contract_run_id,
        topic_id=topic_id,
        hypothesis_id=hypothesis_id,
        hypothesis_statement=hypothesis_statement,
        evaluator_identity=evaluator_identity,
        expected_evidence=evidence.payload,
        expected_external_live_promotion_allowed=False,
        route=route,
        max_react_steps=max_react_steps,
        search_top_k=search_top_k,
        max_cost_usd=max_cost_usd,
        max_model_calls=max_model_calls,
        timeout_seconds=timeout_seconds,
        per_call_timeout_seconds=per_call_timeout_seconds,
    )


def _validate_frozen_request_contract(payload: dict[str, Any]) -> None:
    if payload.get("schema_version") != REQUEST_SCHEMA_VERSION:
        raise ValueError("HotpotQA request schema v2 migration is required")
    if payload.get("comparison_contract") != _comparison_contract():
        raise ValueError("HotpotQA comparison contract mismatch")
    if payload.get("retry_policy") != hotpotqa_retry_policy():
        raise ValueError("HotpotQA retry policy mismatch")
    variants = payload.get("variants")
    if not isinstance(variants, dict) or set(variants) != {"direct", "react"}:
        raise ValueError("HotpotQA request must contain exactly two frozen variants")
    budget = payload.get("budget")
    if not isinstance(budget, dict):
        raise ValueError("HotpotQA budget is missing")
    if budget.get("cost_accounting_mode") != COST_ACCOUNTING_MODE:
        raise ValueError("HotpotQA cost accounting mode is invalid")
    if budget.get("usage_telemetry_required") is not True:
        raise ValueError("HotpotQA usage telemetry is required")
    if budget.get("max_cost_usd") != 0.0:
        raise ValueError("HotpotQA max cost must mean zero incremental cash cost")
    _positive_int(budget.get("timeout_seconds"), "timeout_seconds")
    _positive_int(budget.get("per_call_timeout_seconds"), "per_call_timeout_seconds")
    _positive_int(budget.get("max_model_calls"), "max_model_calls")
    evidence = payload.get("evidence")
    evidence_class = evidence.get("class") if isinstance(evidence, dict) else None
    if evidence_class == "production_golden":
        if not isinstance(payload.get("production_environment"), dict):
            raise ValueError("HotpotQA production environment identity is required")
    elif "production_environment" in payload:
        raise ValueError("fixture HotpotQA request cannot claim a production environment")


def load_hotpotqa_experiment_request(path: Path) -> HotpotQAExperimentRequest:
    path = Path(path)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError("HotpotQA experiment request is not valid JSON") from exc
    if not isinstance(payload, dict):
        raise ValueError("HotpotQA experiment request must be an object")
    request_sha256 = str(payload.get("request_sha256") or "")
    request_id = str(payload.get("request_id") or "")
    body = {
        key: value
        for key, value in payload.items()
        if key not in {"request_id", "request_sha256"}
    }
    if _sha256(body) != request_sha256:
        raise ValueError("HotpotQA experiment request SHA-256 mismatch")
    if request_id != f"hotpotqa-request-{request_sha256[:24]}":
        raise ValueError("HotpotQA experiment request ID mismatch")
    _validate_frozen_request_contract(payload)
    evidence = payload.get("evidence")
    if isinstance(evidence, dict) and evidence.get("class") == "production_golden":
        validate_hotpotqa_production_environment_identity(
            payload.get("production_environment"),
            request_path=path,
        )

    benchmark_spec = payload.get("benchmark")
    if not isinstance(benchmark_spec, dict):
        raise ValueError("HotpotQA benchmark binding is missing")
    relative = Path(str(benchmark_spec.get("uri") or ""))
    if relative.is_absolute():
        raise ValueError("HotpotQA benchmark URI must be relative")
    benchmark_path = (path.parent / relative).resolve()
    if not benchmark_path.is_relative_to(path.parent.parent.resolve()):
        raise ValueError("HotpotQA benchmark URI escapes the experiment bundle")
    benchmark_content = benchmark_path.read_bytes()
    benchmark_sha256 = _sha256(benchmark_content)
    if benchmark_sha256 != str(benchmark_spec.get("sha256") or ""):
        raise ValueError("HotpotQA benchmark manifest SHA-256 mismatch")
    benchmark = load_hotpotqa_model_execution_benchmark(benchmark_path)
    workload_ids = tuple(str(item) for item in benchmark_spec.get("workload_ids") or ())
    if workload_ids != benchmark.workload_ids or len(workload_ids) != 50:
        raise ValueError("HotpotQA request workload binding mismatch")
    if payload.get("evidence") != benchmark.evidence:
        raise ValueError("HotpotQA request evidence binding mismatch")

    route_raw = payload.get("model_route")
    if not isinstance(route_raw, dict):
        raise ValueError("HotpotQA model route is missing")
    route = HotpotQAModelRoute(
        provider=str(route_raw.get("provider") or ""),
        model=str(route_raw.get("model") or ""),
        reasoning_effort=str(route_raw.get("reasoning_effort") or ""),
        api_style=str(route_raw.get("api_style") or ""),
    )
    if route.sha256 != str(route_raw.get("sha256") or ""):
        raise ValueError("HotpotQA model route SHA-256 mismatch")
    variants = payload["variants"]
    for variant_name, frozen_prompt in (
        ("direct", DIRECT_PROMPT_TEMPLATE),
        ("react", REACT_PROMPT_TEMPLATE),
    ):
        variant = variants.get(variant_name)
        if not isinstance(variant, dict):
            raise ValueError(f"HotpotQA {variant_name} variant is missing")
        if str(variant.get("route_sha256") or "") != route.sha256:
            raise ValueError("HotpotQA variants do not use one frozen model route")
        prompt = str(variant.get("prompt_template") or "")
        if prompt != frozen_prompt:
            raise ValueError(f"HotpotQA {variant_name} frozen prompt mismatch")
        if _sha256(prompt.encode("utf-8")) != str(
            variant.get("prompt_template_sha256") or ""
        ):
            raise ValueError(f"HotpotQA {variant_name} prompt SHA-256 mismatch")

    evaluator = payload.get("evaluator")
    if not isinstance(evaluator, dict) or not isinstance(evaluator.get("identity"), dict):
        raise ValueError("HotpotQA evaluator identity is missing")
    evaluator_identity = evaluator["identity"]
    evaluator_sha256 = _sha256(evaluator_identity)
    if evaluator_sha256 != str(evaluator.get("sha256") or ""):
        raise ValueError("HotpotQA evaluator SHA-256 mismatch")
    validate_evaluator_identity_payload(evaluator_identity)
    return HotpotQAExperimentRequest(
        request_path=path,
        request_id=request_id,
        request_sha256=request_sha256,
        benchmark_manifest_path=benchmark_path,
        benchmark_manifest_sha256=benchmark_sha256,
        evaluator_sha256=evaluator_sha256,
        workload_ids=workload_ids,
        external_live_promotion_allowed=benchmark.external_live_promotion_allowed,
        payload=payload,
    )
