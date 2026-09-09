import hashlib
import json
from pathlib import Path

import pytest

from getinfo.experiments import hotpotqa_metrics as hotpotqa_metrics_module
from getinfo.experiments.hotpotqa_metrics import (
    AnswerRecord,
    TaskMetrics,
    aggregate_paired_results,
    evaluator_identity,
    evaluator_implementation_fingerprint,
    exact_match,
    normalize_answer,
    paired_bootstrap_ci,
    token_f1,
    validate_evaluator_identity_payload,
)


def test_normalize_answer_uses_official_hotpotqa_style() -> None:
    assert normalize_answer("  The, QUICK! an fox; a dog.  ") == "quick fox dog"


def test_exact_match_compares_normalized_answers() -> None:
    assert exact_match("An Eiffel Tower!", "the eiffel tower") == 1.0
    assert exact_match("Eiffel Tower", "Tower Eiffel") == 0.0


def test_token_f1_uses_multiset_overlap() -> None:
    assert token_f1("red red blue", "red blue blue") == pytest.approx(2 / 3)


@pytest.mark.parametrize(
    ("prediction", "reference", "expected"),
    [
        ("", "", 1.0),
        ("the", "", 1.0),
        ("", "answer", 0.0),
        ("yes", "no", 0.0),
        ("yes indeed", "yes", 0.0),
        ("noanswer", "noanswer", 1.0),
    ],
)
def test_token_f1_handles_empty_and_special_answers(
    prediction: str, reference: str, expected: float
) -> None:
    assert token_f1(prediction, reference) == expected


def test_aggregate_paired_results_preserves_ids_and_computes_hand_checked_means() -> None:
    references = [
        AnswerRecord(task_id="task/02", answer="The Eiffel Tower"),
        AnswerRecord(task_id="Task 01", answer="yes"),
    ]
    direct = [
        AnswerRecord(task_id="Task 01", answer="no"),
        AnswerRecord(task_id="task/02", answer="Eiffel Tower"),
    ]
    react = [
        AnswerRecord(task_id="task/02", answer="Tower Paris"),
        AnswerRecord(task_id="Task 01", answer="yes"),
    ]

    result = aggregate_paired_results(references, direct, react)

    assert result.task_ids == ("task/02", "Task 01")
    assert result.direct_em == 0.5
    assert result.direct_f1 == 0.5
    assert result.react_em == 0.5
    assert result.react_f1 == 0.75
    assert result.paired_em_delta == 0.0
    assert result.paired_f1_delta == 0.25
    assert result.per_task == (
        TaskMetrics("task/02", 1.0, 1.0, 0.0, 0.5, -1.0, -0.5),
        TaskMetrics("Task 01", 0.0, 0.0, 1.0, 1.0, 1.0, 1.0),
    )


@pytest.mark.parametrize(
    ("references", "direct", "react", "message"),
    [
        (
            [AnswerRecord("q1", "a"), AnswerRecord("q1", "b")],
            [AnswerRecord("q1", "a")],
            [AnswerRecord("q1", "a")],
            "duplicate task ID",
        ),
        (
            [AnswerRecord("q1", "a")],
            [],
            [AnswerRecord("q1", "a")],
            "missing task IDs",
        ),
        (
            [AnswerRecord("q1", "a")],
            [AnswerRecord("q2", "a")],
            [AnswerRecord("q1", "a")],
            "mismatched task IDs",
        ),
    ],
)
def test_aggregate_rejects_duplicate_missing_and_mismatched_ids(
    references: list[AnswerRecord],
    direct: list[AnswerRecord],
    react: list[AnswerRecord],
    message: str,
) -> None:
    with pytest.raises(ValueError, match=message):
        aggregate_paired_results(references, direct, react)


def test_paired_bootstrap_is_seeded_paired_and_deterministic() -> None:
    task_metrics = (
        TaskMetrics("q1", 0.0, 0.0, 1.0, 1.0, 1.0, 1.0),
        TaskMetrics("q2", 1.0, 1.0, 0.0, 0.0, -1.0, -1.0),
        TaskMetrics("q3", 0.0, 0.0, 0.5, 0.5, 0.5, 0.5),
    )

    first = paired_bootstrap_ci(task_metrics, seed=11, resample_count=101)
    second = paired_bootstrap_ci(task_metrics, seed=11, resample_count=101)

    assert first == second
    assert first.em == first.f1
    assert -1.0 <= first.em.lower <= first.em.upper <= 1.0


def test_paired_bootstrap_matches_hand_derived_seeded_percentiles() -> None:
    task_metrics = (
        TaskMetrics("q0", 0.0, 0.8, 1.0, 0.0, 1.0, -0.8),
        TaskMetrics("q1", 1.0, 0.1, 0.0, 0.7, -1.0, 0.6),
        TaskMetrics("q2", 0.0, 0.3, 0.0, 0.5, 0.0, 0.2),
        TaskMetrics("q3", 0.0, 0.05, 1.0, 0.95, 1.0, 0.9),
    )

    # Random(23) produces these shared index samples, four draws per replicate:
    # 2002, 3321, 1230, 1300, 0330, 3201, 0211, 2222.
    # The sorted EM means are [-.25, 0, .25, .25, .25, .5, .5, 1].
    # The sorted F1 means are [-.3, -.025, .05, .15, .2, .225, .225, .65].
    # Linear interpolation at positions .175 and 6.825 gives the literals below.
    result = paired_bootstrap_ci(task_metrics, seed=23, resample_count=8)

    assert result.em.lower == pytest.approx(-0.20625)
    assert result.em.upper == pytest.approx(0.9125)
    assert result.f1.lower == pytest.approx(-0.251875)
    assert result.f1.upper == pytest.approx(0.575625)


@pytest.mark.parametrize(("seed", "resample_count"), [(True, 10), (1, 0), (1, -2)])
def test_paired_bootstrap_rejects_invalid_configuration(
    seed: int, resample_count: int
) -> None:
    task_metrics = (TaskMetrics("q1", 1.0, 1.0, 1.0, 1.0, 0.0, 0.0),)
    with pytest.raises(ValueError):
        paired_bootstrap_ci(task_metrics, seed=seed, resample_count=resample_count)


def test_paired_bootstrap_rejects_empty_tasks() -> None:
    with pytest.raises(ValueError, match="at least one task"):
        paired_bootstrap_ci((), seed=1, resample_count=10)


def test_evaluator_identity_payload_and_hash_cover_frozen_configuration() -> None:
    identity = evaluator_identity(seed=17, resample_count=200)
    expected_payload = {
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
                "punctuation_characters": "!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~",
                "article_pattern": r"\b(a|an|the)\b",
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
            "confidence_level": 0.95,
            "resampling_unit": "task",
            "sample_size": "task_count_with_replacement",
            "resampling_indices": "shared_for_em_and_f1_task_deltas",
            "variant_pairing": "precomputed_react_minus_direct_task_deltas",
            "percentile_interpolation": "linear",
            "percentile_position": "(sample_count - 1) * probability",
            "interval_quantiles": [0.025, 0.975],
            "random_generator": "local_python_random.Random",
            "seed": 17,
            "resamples": 200,
        },
    }
    expected_hash = hashlib.sha256(
        json.dumps(
            expected_payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        ).encode("utf-8")
    ).hexdigest()

    assert identity.payload == expected_payload
    assert identity.sha256 == expected_hash
    assert evaluator_identity(seed=17, resample_count=200) == identity


def test_evaluator_implementation_fingerprint_is_deterministic_and_component_bound() -> None:
    first = evaluator_implementation_fingerprint()
    second = evaluator_implementation_fingerprint()

    assert first == second
    assert first["algorithm"] == "python_source_sha256_v3"
    components = first["components"]
    assert isinstance(components, dict)
    assert set(components) >= {
        "normalize_answer",
        "exact_match",
        "token_f1",
        "aggregate_paired_results",
        "paired_bootstrap_ci",
        "module:hotpotqa_metrics.py",
        "module:hotpotqa_benchmark.py",
        "module:hotpotqa_experiment.py",
        "module:hotpotqa_runner.py",
        "module:hotpotqa_worker.py",
        "module:harness/adapters/cpa.py",
        "module:hotpotqa_external.py",
    }
    assert all(len(value) == 64 for value in components.values())
    canonical_components = json.dumps(
        components,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    assert first["sha256"] == hashlib.sha256(canonical_components).hexdigest()


@pytest.mark.parametrize(
    ("relative_path", "component_name"),
    [
        ("experiments/hotpotqa_worker.py", "module:hotpotqa_worker.py"),
        ("harness/adapters/cpa.py", "module:harness/adapters/cpa.py"),
        ("experiments/hotpotqa_external.py", "module:hotpotqa_external.py"),
    ],
)
def test_evaluator_implementation_fingerprint_changes_with_runtime_source_mutation(
    monkeypatch: pytest.MonkeyPatch,
    relative_path: str,
    component_name: str,
) -> None:
    package_root = Path(hotpotqa_metrics_module.__file__).resolve().parents[1]
    target_path = (package_root / relative_path).resolve()
    original_read_text = Path.read_text
    before = evaluator_implementation_fingerprint()

    def read_text_with_mutation(path: Path, *args, **kwargs) -> str:
        source = original_read_text(path, *args, **kwargs)
        if path.resolve() == target_path:
            return source + "\n# fingerprint mutation probe\n"
        return source

    monkeypatch.setattr(Path, "read_text", read_text_with_mutation)
    after = evaluator_implementation_fingerprint()

    assert before["components"][component_name] != after["components"][component_name]
    assert before["sha256"] != after["sha256"]


def test_evaluator_identity_validation_rejects_stale_implementation_hash() -> None:
    payload = evaluator_identity(seed=17, resample_count=200).payload
    validate_evaluator_identity_payload(payload)
    implementation = payload["implementation"]
    assert isinstance(implementation, dict)
    implementation["sha256"] = "0" * 64

    with pytest.raises(ValueError, match="evaluator implementation"):
        validate_evaluator_identity_payload(payload)


def test_evaluator_identity_payload_is_defensive_and_json_serializable() -> None:
    identity = evaluator_identity(seed=17, resample_count=200)
    original_payload = identity.payload
    original_hash = identity.sha256

    original_payload["version"] = "mutated"
    scoring = original_payload["scoring"]
    assert isinstance(scoring, dict)
    token_f1_policy = scoring["token_f1"]
    assert isinstance(token_f1_policy, dict)
    special_answers = token_f1_policy["special_answers"]
    assert isinstance(special_answers, list)
    special_answers.append("mutated")

    fresh_payload = identity.payload
    assert fresh_payload["version"] == "2.0.0"
    fresh_scoring = fresh_payload["scoring"]
    assert isinstance(fresh_scoring, dict)
    fresh_token_f1_policy = fresh_scoring["token_f1"]
    assert isinstance(fresh_token_f1_policy, dict)
    assert fresh_token_f1_policy["special_answers"] == ["yes", "no", "noanswer"]
    assert identity.sha256 == original_hash
    assert json.loads(json.dumps(fresh_payload)) == fresh_payload


@pytest.mark.parametrize(("seed", "resample_count"), [(False, 10), (1, 0)])
def test_evaluator_identity_rejects_invalid_bootstrap_configuration(
    seed: int, resample_count: int
) -> None:
    with pytest.raises(ValueError):
        evaluator_identity(seed=seed, resample_count=resample_count)
