from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil

import pytest

from getinfo.experiments.hotpotqa_benchmark import (
    DEFAULT_HOTPOTQA_SAMPLE_SEED,
    FixtureHotpotQAEvidence,
    freeze_hotpotqa_benchmark,
    freeze_hotpotqa_fixture_benchmark,
    load_frozen_hotpotqa_benchmark,
    load_hotpotqa_model_execution_benchmark,
)


def _rows() -> list[dict[str, object]]:
    return [
        {
            "_id": f"task-{index}",
            "question": f"Question {index}?",
            "answer": f"Answer {index}",
            "supporting_facts": [[f"Title {index}", 0]],
            "context": [
                [f"Title {index}", [f"Answer {index} appears here."]],
                [f"Distractor {index}", ["Unrelated sentence."]],
            ],
            "type": "bridge" if index % 2 else "comparison",
            "level": ("easy", "medium", "hard")[index % 3],
        }
        for index in range(8)
    ]


def _source(path: Path, rows: list[dict[str, object]] | None = None) -> str:
    content = json.dumps(rows or _rows(), ensure_ascii=False, sort_keys=True).encode("utf-8")
    path.write_bytes(content)
    return hashlib.sha256(content).hexdigest()


def _jsonl(path: Path) -> list[dict[str, object]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _write_jsonl(path: Path, rows: list[dict[str, object]]) -> bytes:
    content = "".join(
        json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
        for row in rows
    ).encode("utf-8")
    path.write_bytes(content)
    return content


def test_freeze_separates_model_tasks_from_gold_and_is_deterministic(tmp_path: Path) -> None:
    source = tmp_path / "hotpot_dev_distractor_v1.json"
    source_sha256 = _source(source)

    evidence = FixtureHotpotQAEvidence(
        fixture_id="unit-eight-rows",
        purpose="benchmark determinism regression",
    )
    first = freeze_hotpotqa_fixture_benchmark(
        source_path=source,
        output_dir=tmp_path / "first",
        sample_size=5,
        seed=DEFAULT_HOTPOTQA_SAMPLE_SEED,
        source_url="https://hotpotqa.github.io/",
        retrieval_url="https://mirror.example/pinned/hotpot_dev_distractor_v1.json",
        evidence=evidence,
    )
    second = freeze_hotpotqa_fixture_benchmark(
        source_path=source,
        output_dir=tmp_path / "second",
        sample_size=5,
        seed=DEFAULT_HOTPOTQA_SAMPLE_SEED,
        source_url="https://hotpotqa.github.io/",
        retrieval_url="https://mirror.example/pinned/hotpot_dev_distractor_v1.json",
        evidence=evidence,
    )

    assert first.manifest_sha256 == second.manifest_sha256
    assert first.workload_ids == second.workload_ids
    assert len(first.workload_ids) == 5
    tasks = _jsonl(first.tasks_path)
    gold = _jsonl(first.gold_path)
    assert [item["id"] for item in tasks] == list(first.workload_ids)
    assert [item["id"] for item in gold] == list(first.workload_ids)
    assert all("answer" not in item and "supporting_facts" not in item for item in tasks)
    assert all(set(item) == {"id", "answer", "supporting_facts"} for item in gold)
    assert first.manifest["selection"] == {
        "algorithm": "sha256_seeded_rank_v1",
        "sample_size": 5,
        "seed": DEFAULT_HOTPOTQA_SAMPLE_SEED,
    }
    assert first.manifest["license"] == "CC-BY-SA-4.0"
    assert first.manifest["source"]["sha256"] == source_sha256
    assert first.manifest["source"]["canonical_url"] == "https://hotpotqa.github.io/"
    assert first.manifest["source"]["retrieval_url"].startswith("https://mirror.example/")
    assert first.manifest["source"]["record_count"] == 8
    assert first.manifest["evidence"] == {
        "class": "fixture",
        "external_live_promotion_allowed": False,
        "fixture_id": "unit-eight-rows",
        "purpose": "benchmark determinism regression",
    }


def test_production_freeze_rejects_noncanonical_source_even_without_optional_flags(
    tmp_path: Path,
) -> None:
    source = tmp_path / "source.json"
    _source(source)

    with pytest.raises(ValueError, match="official source SHA-256"):
        freeze_hotpotqa_benchmark(
            source_path=source,
            output_dir=tmp_path / "must-not-freeze",
        )


def test_production_freeze_matches_immutable_authority_manifest(
    tmp_path: Path,
) -> None:
    repository_root = Path(__file__).resolve().parents[1]
    validation_root = (
        repository_root
        / "output"
        / "goal-validation"
        / "shunyu-corpus-live-20260824T040000Z"
    )
    authority_dir = validation_root / "hotpotqa" / "benchmark"
    authority = json.loads(
        (authority_dir / "manifest.json").read_text(encoding="utf-8")
    )

    fresh = freeze_hotpotqa_benchmark(
        source_path=validation_root / "hotpot_dev_distractor_v1.json",
        output_dir=tmp_path / "fresh-production-freeze",
        retrieval_url=authority["source"]["retrieval_url"],
    )

    assert list(fresh.workload_ids) == authority["workload_ids"]
    assert fresh.manifest["artifacts"] == authority["artifacts"]
    assert fresh.tasks_path.read_bytes() == (authority_dir / "tasks.jsonl").read_bytes()
    assert fresh.gold_path.read_bytes() == (authority_dir / "gold.jsonl").read_bytes()


def test_fixture_freeze_rejects_duplicate_ids(tmp_path: Path) -> None:
    evidence = FixtureHotpotQAEvidence(
        fixture_id="duplicate-regression",
        purpose="duplicate ID rejection",
    )

    duplicate_rows = _rows()
    duplicate_rows[1]["_id"] = duplicate_rows[0]["_id"]
    duplicate_source = tmp_path / "duplicates.json"
    duplicate_sha256 = _source(duplicate_source, duplicate_rows)
    with pytest.raises(ValueError, match="duplicate HotpotQA task id"):
        freeze_hotpotqa_fixture_benchmark(
            source_path=duplicate_source,
            output_dir=tmp_path / "duplicates",
            sample_size=5,
            evidence=evidence,
        )


def test_load_verifies_every_frozen_artifact_and_exact_workload_alignment(tmp_path: Path) -> None:
    source = tmp_path / "source.json"
    source_sha256 = _source(source)
    frozen = freeze_hotpotqa_fixture_benchmark(
        source_path=source,
        output_dir=tmp_path / "frozen",
        sample_size=5,
        evidence=FixtureHotpotQAEvidence(
            fixture_id="artifact-integrity",
            purpose="artifact tamper regression",
        ),
    )

    loaded = load_frozen_hotpotqa_benchmark(frozen.manifest_path)

    assert loaded.manifest_sha256 == frozen.manifest_sha256
    assert loaded.workload_ids == frozen.workload_ids
    frozen.tasks_path.write_text(
        frozen.tasks_path.read_text(encoding="utf-8") + '{"id":"injected"}\n',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="tasks artifact SHA-256 mismatch"):
        load_frozen_hotpotqa_benchmark(frozen.manifest_path)


def test_load_rejects_answer_leak_even_if_manifest_hash_is_rewritten(tmp_path: Path) -> None:
    source = tmp_path / "source.json"
    source_sha256 = _source(source)
    frozen = freeze_hotpotqa_fixture_benchmark(
        source_path=source,
        output_dir=tmp_path / "frozen",
        sample_size=5,
        evidence=FixtureHotpotQAEvidence(
            fixture_id="gold-leak",
            purpose="gold field leak regression",
        ),
    )
    tasks = _jsonl(frozen.tasks_path)
    tasks[0]["answer"] = "leaked gold"
    encoded = "".join(
        json.dumps(item, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
        for item in tasks
    )
    frozen.tasks_path.write_text(encoded, encoding="utf-8")
    manifest = json.loads(frozen.manifest_path.read_text(encoding="utf-8"))
    manifest["artifacts"]["tasks"]["sha256"] = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
    manifest["artifacts"]["tasks"]["size_bytes"] = len(encoded.encode("utf-8"))
    frozen.manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="model task contains gold-only fields"):
        load_frozen_hotpotqa_benchmark(frozen.manifest_path)


def test_model_execution_loader_verifies_tasks_without_touching_gold(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "source.json"
    _source(source)
    frozen = freeze_hotpotqa_fixture_benchmark(
        source_path=source,
        output_dir=tmp_path / "frozen",
        sample_size=5,
        evidence=FixtureHotpotQAEvidence(
            fixture_id="model-view",
            purpose="prove evaluator-only gold access",
        ),
    )
    original_read_bytes = Path.read_bytes
    opened: list[Path] = []

    def guarded_read_bytes(path: Path) -> bytes:
        opened.append(path)
        if path.name == "gold.jsonl":
            raise AssertionError("model execution loader touched evaluator-only gold")
        return original_read_bytes(path)

    monkeypatch.setattr(Path, "read_bytes", guarded_read_bytes)

    model_view = load_hotpotqa_model_execution_benchmark(frozen.manifest_path)

    assert model_view.workload_ids == frozen.workload_ids
    assert model_view.tasks_path == frozen.tasks_path
    assert all(path.name != "gold.jsonl" for path in opened)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("url", "https://unrelated.example/hotpot.json"),
        ("retrieval_url", ""),
        ("retrieval_url", "file:///tmp/hotpot.json"),
    ],
)
def test_production_loader_rejects_incomplete_or_false_retrieval_provenance(
    tmp_path: Path,
    field: str,
    value: str,
) -> None:
    repository_root = Path(__file__).resolve().parents[1]
    actual_benchmark = (
        repository_root
        / "output"
        / "goal-validation"
        / "shunyu-corpus-live-20260824T040000Z"
        / "hotpotqa"
        / "benchmark"
    )
    copied_benchmark = tmp_path / "benchmark"
    shutil.copytree(actual_benchmark, copied_benchmark)
    manifest_path = copied_benchmark / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["source"][field] = value
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="production-golden benchmark identity"):
        load_hotpotqa_model_execution_benchmark(manifest_path)


def test_production_loader_rejects_self_consistent_rehashed_fabricated_workload(
    tmp_path: Path,
) -> None:
    repository_root = Path(__file__).resolve().parents[1]
    actual_benchmark = (
        repository_root
        / "output"
        / "goal-validation"
        / "shunyu-corpus-live-20260824T040000Z"
        / "hotpotqa"
        / "benchmark"
    )
    copied_benchmark = tmp_path / "benchmark"
    shutil.copytree(actual_benchmark, copied_benchmark)

    fabricated_ids = [f"fabricated-{index:02d}" for index in range(50)]
    fabricated_tasks = [
        {
            "id": task_id,
            "question": f"Fabricated question {index}?",
            "context": [
                [f"Fabricated title {index}", ["Fabricated evidence sentence."]]
            ],
            "type": "bridge",
            "level": "hard",
        }
        for index, task_id in enumerate(fabricated_ids)
    ]
    fabricated_gold = [
        {
            "id": task_id,
            "answer": f"Fabricated answer {index}",
            "supporting_facts": [[f"Fabricated title {index}", 0]],
        }
        for index, task_id in enumerate(fabricated_ids)
    ]
    tasks_content = _write_jsonl(
        copied_benchmark / "tasks.jsonl", fabricated_tasks
    )
    gold_content = _write_jsonl(copied_benchmark / "gold.jsonl", fabricated_gold)

    manifest_path = copied_benchmark / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["workload_ids"] = fabricated_ids
    for name, content in (("tasks", tasks_content), ("gold", gold_content)):
        manifest["artifacts"][name].update(
            {
                "record_count": 50,
                "sha256": hashlib.sha256(content).hexdigest(),
                "size_bytes": len(content),
            }
        )
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="production-golden benchmark identity"):
        load_hotpotqa_model_execution_benchmark(manifest_path)
