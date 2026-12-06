"""Deterministic metrics for paired HotpotQA direct-vs-ReAct evaluation."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import hashlib
import inspect
import json
import math
import random
import re
import string
from pathlib import Path
from typing import Final, Sequence


_ARTICLES: Final[re.Pattern[str]] = re.compile(r"\b(a|an|the)\b")
_SPECIAL_ANSWERS: Final[frozenset[str]] = frozenset({"yes", "no", "noanswer"})
_CONFIDENCE_LEVEL: Final[float] = 0.95


@dataclass(frozen=True, slots=True)
class AnswerRecord:
    task_id: str
    answer: str


@dataclass(frozen=True, slots=True)
class TaskMetrics:
    task_id: str
    direct_em: float
    direct_f1: float
    react_em: float
    react_f1: float
    em_delta: float
    f1_delta: float


@dataclass(frozen=True, slots=True)
class PairedAggregate:
    task_ids: tuple[str, ...]
    per_task: tuple[TaskMetrics, ...]
    direct_em: float
    direct_f1: float
    react_em: float
    react_f1: float
    paired_em_delta: float
    paired_f1_delta: float


@dataclass(frozen=True, slots=True)
class ConfidenceInterval:
    lower: float
    upper: float


@dataclass(frozen=True, slots=True)
class PairedBootstrapResult:
    em: ConfidenceInterval
    f1: ConfidenceInterval


@dataclass(frozen=True, slots=True)
class EvaluatorIdentity:
    _canonical_payload: str
    sha256: str

    @property
    def payload(self) -> dict[str, object]:
        """Return a JSON-ready defensive copy of the fingerprinted payload."""

        payload = json.loads(self._canonical_payload)
        if not isinstance(payload, dict):
            raise RuntimeError("evaluator identity payload must be a JSON object")
        return payload


def normalize_answer(answer: str) -> str:
    """Apply the official-style HotpotQA answer normalization steps."""

    if not isinstance(answer, str):
        raise TypeError("answer must be a string")
    lowered = answer.lower()
    without_punctuation = lowered.translate(str.maketrans("", "", string.punctuation))
    without_articles = _ARTICLES.sub(" ", without_punctuation)
    return " ".join(without_articles.split())


def exact_match(prediction: str, reference: str) -> float:
    return float(normalize_answer(prediction) == normalize_answer(reference))


def token_f1(prediction: str, reference: str) -> float:
    prediction_tokens = normalize_answer(prediction).split()
    reference_tokens = normalize_answer(reference).split()

    if not prediction_tokens and not reference_tokens:
        return 1.0
    if not prediction_tokens or not reference_tokens:
        return 0.0

    prediction_normalized = " ".join(prediction_tokens)
    reference_normalized = " ".join(reference_tokens)
    if (
        prediction_normalized in _SPECIAL_ANSWERS
        or reference_normalized in _SPECIAL_ANSWERS
    ) and prediction_normalized != reference_normalized:
        return 0.0

    overlap = sum((Counter(prediction_tokens) & Counter(reference_tokens)).values())
    if overlap == 0:
        return 0.0
    precision = overlap / len(prediction_tokens)
    recall = overlap / len(reference_tokens)
    return 2 * precision * recall / (precision + recall)


def _index_records(
    records: Sequence[AnswerRecord], *, label: str
) -> dict[str, AnswerRecord]:
    indexed: dict[str, AnswerRecord] = {}
    for record in records:
        if not isinstance(record, AnswerRecord):
            raise TypeError(f"{label} entries must be AnswerRecord values")
        if not record.task_id:
            raise ValueError(f"{label} contains a missing task ID")
        if record.task_id in indexed:
            raise ValueError(f"{label} contains duplicate task ID: {record.task_id!r}")
        indexed[record.task_id] = record
    return indexed


def _validate_output_ids(
    reference_ids: set[str], output_ids: set[str], *, label: str
) -> None:
    if output_ids == reference_ids:
        return
    if output_ids < reference_ids:
        missing = sorted(reference_ids - output_ids)
        raise ValueError(f"{label} has missing task IDs: {missing!r}")
    missing = sorted(reference_ids - output_ids)
    extra = sorted(output_ids - reference_ids)
    raise ValueError(
        f"{label} has mismatched task IDs; missing={missing!r}, extra={extra!r}"
    )


def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values)


def aggregate_paired_results(
    references: Sequence[AnswerRecord],
    direct_outputs: Sequence[AnswerRecord],
    react_outputs: Sequence[AnswerRecord],
) -> PairedAggregate:
    reference_by_id = _index_records(references, label="references")
    direct_by_id = _index_records(direct_outputs, label="direct outputs")
    react_by_id = _index_records(react_outputs, label="ReAct outputs")
    if not reference_by_id:
        raise ValueError("paired aggregation requires at least one task")

    reference_ids = set(reference_by_id)
    _validate_output_ids(reference_ids, set(direct_by_id), label="direct outputs")
    _validate_output_ids(reference_ids, set(react_by_id), label="ReAct outputs")

    task_ids = tuple(reference_by_id)
    task_metrics: list[TaskMetrics] = []
    for task_id in task_ids:
        reference = reference_by_id[task_id].answer
        direct = direct_by_id[task_id].answer
        react = react_by_id[task_id].answer
        direct_em = exact_match(direct, reference)
        direct_f1 = token_f1(direct, reference)
        react_em = exact_match(react, reference)
        react_f1 = token_f1(react, reference)
        task_metrics.append(
            TaskMetrics(
                task_id=task_id,
                direct_em=direct_em,
                direct_f1=direct_f1,
                react_em=react_em,
                react_f1=react_f1,
                em_delta=react_em - direct_em,
                f1_delta=react_f1 - direct_f1,
            )
        )

    per_task = tuple(task_metrics)
    direct_em_values = [task.direct_em for task in per_task]
    direct_f1_values = [task.direct_f1 for task in per_task]
    react_em_values = [task.react_em for task in per_task]
    react_f1_values = [task.react_f1 for task in per_task]
    em_deltas = [task.em_delta for task in per_task]
    f1_deltas = [task.f1_delta for task in per_task]
    return PairedAggregate(
        task_ids=task_ids,
        per_task=per_task,
        direct_em=_mean(direct_em_values),
        direct_f1=_mean(direct_f1_values),
        react_em=_mean(react_em_values),
        react_f1=_mean(react_f1_values),
        paired_em_delta=_mean(em_deltas),
        paired_f1_delta=_mean(f1_deltas),
    )


def _validate_bootstrap_config(*, seed: int, resample_count: int) -> None:
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError("seed must be an integer")
    if (
        isinstance(resample_count, bool)
        or not isinstance(resample_count, int)
        or resample_count <= 0
    ):
        raise ValueError("resample_count must be a positive integer")


def _percentile(sorted_values: Sequence[float], probability: float) -> float:
    position = (len(sorted_values) - 1) * probability
    lower_index = math.floor(position)
    upper_index = math.ceil(position)
    if lower_index == upper_index:
        return sorted_values[lower_index]
    fraction = position - lower_index
    return (
        sorted_values[lower_index] * (1.0 - fraction)
        + sorted_values[upper_index] * fraction
    )


def paired_bootstrap_ci(
    task_metrics: Sequence[TaskMetrics], *, seed: int, resample_count: int
) -> PairedBootstrapResult:
    _validate_bootstrap_config(seed=seed, resample_count=resample_count)
    if not task_metrics:
        raise ValueError("paired bootstrap requires at least one task")

    seen_ids: set[str] = set()
    for task in task_metrics:
        if not isinstance(task, TaskMetrics):
            raise TypeError("task_metrics entries must be TaskMetrics values")
        if not task.task_id:
            raise ValueError("task_metrics contains a missing task ID")
        if task.task_id in seen_ids:
            raise ValueError(f"task_metrics contains duplicate task ID: {task.task_id!r}")
        seen_ids.add(task.task_id)

    random_generator = random.Random(seed)
    task_count = len(task_metrics)
    em_bootstrap_means: list[float] = []
    f1_bootstrap_means: list[float] = []
    for _ in range(resample_count):
        sampled_indices = [random_generator.randrange(task_count) for _ in range(task_count)]
        em_bootstrap_means.append(
            sum(task_metrics[index].em_delta for index in sampled_indices) / task_count
        )
        f1_bootstrap_means.append(
            sum(task_metrics[index].f1_delta for index in sampled_indices) / task_count
        )

    em_bootstrap_means.sort()
    f1_bootstrap_means.sort()
    tail_probability = (1.0 - _CONFIDENCE_LEVEL) / 2.0
    return PairedBootstrapResult(
        em=ConfidenceInterval(
            lower=_percentile(em_bootstrap_means, tail_probability),
            upper=_percentile(em_bootstrap_means, 1.0 - tail_probability),
        ),
        f1=ConfidenceInterval(
            lower=_percentile(f1_bootstrap_means, tail_probability),
            upper=_percentile(f1_bootstrap_means, 1.0 - tail_probability),
        ),
    )


def _source_sha256(value: object) -> str:
    source = inspect.getsource(value).replace("\r\n", "\n").replace("\r", "\n")
    return hashlib.sha256(source.encode("utf-8")).hexdigest()


def _module_source_sha256(relative_path: str) -> str:
    package_root = Path(__file__).resolve().parents[1]
    path = (package_root / relative_path).resolve()
    if not path.is_relative_to(package_root):
        raise ValueError("evaluator fingerprint source escapes the getinfo package")
    source = path.read_text(encoding="utf-8").replace("\r\n", "\n").replace(
        "\r", "\n"
    )
    return hashlib.sha256(source.encode("utf-8")).hexdigest()


def evaluator_implementation_fingerprint() -> dict[str, object]:
    """Fingerprint the executable scoring and paired-evaluation implementation."""

    components = {
        value.__name__: _source_sha256(value)
        for value in (
            normalize_answer,
            exact_match,
            token_f1,
            _index_records,
            _validate_output_ids,
            _mean,
            aggregate_paired_results,
            _validate_bootstrap_config,
            _percentile,
            paired_bootstrap_ci,
        )
    }
    components.update(
        {
            "module:hotpotqa_metrics.py": _module_source_sha256(
                "experiments/hotpotqa_metrics.py"
            ),
            "module:hotpotqa_benchmark.py": _module_source_sha256(
                "experiments/hotpotqa_benchmark.py"
            ),
            "module:hotpotqa_experiment.py": _module_source_sha256(
                "experiments/hotpotqa_experiment.py"
            ),
            "module:hotpotqa_runner.py": _module_source_sha256(
                "experiments/hotpotqa_runner.py"
            ),
            "module:hotpotqa_worker.py": _module_source_sha256(
                "experiments/hotpotqa_worker.py"
            ),
            "module:harness/adapters/cpa.py": _module_source_sha256(
                "harness/adapters/cpa.py"
            ),
            "module:hotpotqa_external.py": _module_source_sha256(
                "experiments/hotpotqa_external.py"
            ),
        }
    )
    canonical_components = json.dumps(
        components,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return {
        "algorithm": "python_source_sha256_v3",
        "components": components,
        "sha256": hashlib.sha256(canonical_components).hexdigest(),
    }


def evaluator_identity(*, seed: int, resample_count: int) -> EvaluatorIdentity:
    _validate_bootstrap_config(seed=seed, resample_count=resample_count)
    payload: dict[str, object] = {
        "algorithm": "hotpotqa_direct_vs_react_metrics",
        "version": "2.0.0",
        "implementation": evaluator_implementation_fingerprint(),
        "scoring": {
            "normalization": {
                "version": "hotpotqa_official_style_v1",
                "ordered_steps": [
                    "str.lower",
                    "remove_ascii_string_punctuation",
                    "remove_english_articles_a_an_the",
                    "collapse_whitespace_with_split_join",
                ],
                "punctuation_characters": string.punctuation,
                "article_pattern": _ARTICLES.pattern,
                "article_matching": "regex_word_boundaries",
            },
            "exact_match": {
                "comparison": "normalized_string_equality",
                "match_score": 1.0,
                "mismatch_score": 0.0,
            },
            "token_f1": {
                "tokenization": "normalized_whitespace_tokens",
                "overlap": "multiset_intersection",
                "formula": "harmonic_mean_precision_recall",
                "empty_empty_score": 1.0,
                "one_empty_score": 0.0,
                "zero_overlap_score": 0.0,
                "special_answers": ["yes", "no", "noanswer"],
                "special_answer_comparison": "after_normalization",
                "special_answer_trigger": "either_answer_is_special",
                "mismatched_special_answer_score": 0.0,
            },
        },
        "aggregation": {
            "task_alignment": "exact_task_id_set",
            "task_order": "reference_input_order",
            "duplicate_task_ids": "reject",
            "missing_or_mismatched_task_ids": "reject",
            "task_mean": "arithmetic_mean",
            "delta_direction": "react_minus_direct",
            "paired_delta": "arithmetic_mean_of_task_deltas",
        },
        "bootstrap": {
            "method": "paired_percentile",
            "confidence_level": _CONFIDENCE_LEVEL,
            "resampling_unit": "task",
            "sample_size": "task_count_with_replacement",
            "resampling_indices": "shared_for_em_and_f1_task_deltas",
            "variant_pairing": "precomputed_react_minus_direct_task_deltas",
            "percentile_interpolation": "linear",
            "percentile_position": "(sample_count - 1) * probability",
            "interval_quantiles": [0.025, 0.975],
            "random_generator": "local_python_random.Random",
            "seed": seed,
            "resamples": resample_count,
        },
    }
    canonical_payload = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    )
    return EvaluatorIdentity(
        _canonical_payload=canonical_payload,
        sha256=hashlib.sha256(canonical_payload.encode("utf-8")).hexdigest(),
    )


def validate_evaluator_identity_payload(payload: dict[str, object]) -> None:
    """Require an evaluator identity bound to the currently executing source."""

    if not isinstance(payload, dict):
        raise ValueError("evaluator identity payload must be an object")
    implementation = payload.get("implementation")
    if implementation != evaluator_implementation_fingerprint():
        raise ValueError("evaluator implementation fingerprint mismatch")
    bootstrap = payload.get("bootstrap")
    if not isinstance(bootstrap, dict):
        raise ValueError("evaluator bootstrap identity is missing")
    seed = bootstrap.get("seed")
    resample_count = bootstrap.get("resamples")
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError("evaluator bootstrap seed must be an integer")
    if isinstance(resample_count, bool) or not isinstance(resample_count, int):
        raise ValueError("evaluator bootstrap resamples must be an integer")
    expected = evaluator_identity(seed=seed, resample_count=resample_count).payload
    if payload != expected:
        raise ValueError("evaluator identity does not match the frozen implementation")
