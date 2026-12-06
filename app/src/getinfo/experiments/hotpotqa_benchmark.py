from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


DEFAULT_HOTPOTQA_SAMPLE_SEED = "getinfo-shunyu-agent-systems-hotpotqa-v1"
HOTPOTQA_DEV_DISTRACTOR_SOURCE_SHA256 = (
    "e3da074df24e8369009918aa5cdbdd254dadcde4c63f7569d36afd6f2268caa8"
)
HOTPOTQA_DEV_DISTRACTOR_SOURCE_RECORD_COUNT = 7405
HOTPOTQA_DEV_DISTRACTOR_SOURCE_SIZE_BYTES = 61065698
HOTPOTQA_DEV_DISTRACTOR_SAMPLE_SIZE = 50
HOTPOTQA_DEV_DISTRACTOR_SPLIT = "dev_distractor_v1"
HOTPOTQA_LICENSE = "CC-BY-SA-4.0"
HOTPOTQA_CANONICAL_URL = (
    "https://curtis.ml.cmu.edu/datasets/hotpot/hotpot_dev_distractor_v1.json"
)
HOTPOTQA_DEV_DISTRACTOR_WORKLOAD_IDS = (
    "5ae0b2f25542993d6555ec1c",
    "5ab43179554299233955004d",
    "5a7e689f55429934daa2fc1c",
    "5ae25c815542992decbdcccc",
    "5ac42ae45542997ea680ca18",
    "5a7bb7f2554299042af8f7b6",
    "5a8b770f5542995d1e6f13a7",
    "5a88e3cc5542997e5c09a6c2",
    "5ae0345855429924de1b705f",
    "5ae20cd25542997283cd2376",
    "5a8aeadc55429950cd6afbe0",
    "5a83972f5542996488c2e46d",
    "5abaf6865542996cc5e49f3c",
    "5a8a833855429970aeb702fe",
    "5a887f5c554299206df2b2c0",
    "5a73987c55429978a71e9039",
    "5ac4d717554299076e296e0e",
    "5ac448185542995c82c4ad1b",
    "5a871e265542991e771816d1",
    "5adea0c5554299728e26c776",
    "5adbfaa655429947ff173888",
    "5ae75a5a5542991bbc9761f3",
    "5ab90f5755429934fafe6e57",
    "5ae7690c5542995703ce8c22",
    "5a74cfed5542993748c896ea",
    "5a78b5f7554299148911f95b",
    "5a7353b35542994cef4bc54f",
    "5ae136375542997b2ef7d12f",
    "5ae129115542990adbacf722",
    "5a8810485542997e5c09a590",
    "5a763986554299109176e6bd",
    "5a8b452655429971feec468e",
    "5a81adfc55429903bc27b9a4",
    "5ae057fd55429945ae959328",
    "5adfa97555429942ec259ae1",
    "5a7fa2ad5542994857a76792",
    "5a8dad37554299068b959d94",
    "5ab674b7554299110f219a0c",
    "5a81b2505542995ce29dcc32",
    "5ae43d7f5542996836b02c59",
    "5ae70f4c5542991bbc9761b2",
    "5a89cc99554299669944a5ae",
    "5a83316b5542993344745fe5",
    "5a7a88e455429941d65f268c",
    "5a7e08b55542997cc2c474fe",
    "5ade04a65542997545bbbe20",
    "5ae5559c55429960a22e02ba",
    "5adfeab455429942ec259b86",
    "5ae08a0455429924de1b70fc",
    "5a840e395542992ef85e239d",
)
HOTPOTQA_DEV_DISTRACTOR_TASKS_SHA256 = (
    "807c3836d4021da01293ba6d361ddfcc3d13a7907cd4d7832c0e24ade85f68af"
)
HOTPOTQA_DEV_DISTRACTOR_TASKS_SIZE_BYTES = 307393
HOTPOTQA_DEV_DISTRACTOR_TASKS_RECORD_COUNT = 50
HOTPOTQA_DEV_DISTRACTOR_GOLD_SHA256 = (
    "4cfe142184e348e882862f11c77a1b05c9a5bc6f966f2e4e574481a86e6cdf6f"
)
HOTPOTQA_DEV_DISTRACTOR_GOLD_SIZE_BYTES = 7129
HOTPOTQA_DEV_DISTRACTOR_GOLD_RECORD_COUNT = 50


@dataclass(frozen=True, slots=True)
class FixtureHotpotQAEvidence:
    fixture_id: str
    purpose: str

    def __post_init__(self) -> None:
        if not str(self.fixture_id or "").strip():
            raise ValueError("fixture_id is required")
        if not str(self.purpose or "").strip():
            raise ValueError("fixture purpose is required")

    @property
    def payload(self) -> dict[str, object]:
        return {
            "class": "fixture",
            "external_live_promotion_allowed": False,
            "fixture_id": self.fixture_id.strip(),
            "purpose": self.purpose.strip(),
        }


def _production_evidence() -> dict[str, object]:
    return {
        "class": "production_golden",
        "external_live_promotion_allowed": True,
        "source_identity": "hotpotqa_dev_distractor_v1_sha256",
    }


@dataclass(frozen=True)
class FrozenHotpotQABenchmark:
    manifest_path: Path
    tasks_path: Path
    gold_path: Path
    manifest_sha256: str
    workload_ids: tuple[str, ...]
    manifest: dict[str, Any]
    evidence: dict[str, object]
    external_live_promotion_allowed: bool


@dataclass(frozen=True)
class FrozenHotpotQAModelExecutionBenchmark:
    manifest_path: Path
    tasks_path: Path
    manifest_sha256: str
    workload_ids: tuple[str, ...]
    manifest: dict[str, Any]
    evidence: dict[str, object]
    external_live_promotion_allowed: bool


def _sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _is_http_url(value: object) -> bool:
    parsed = urlparse(str(value or ""))
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def _jsonl_bytes(rows: list[dict[str, Any]]) -> bytes:
    return "".join(
        json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
        for row in rows
    ).encode("utf-8")


def _write(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes(content)
    temporary.replace(path)


def _strings(value: object, name: str) -> list[str]:
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise ValueError(f"HotpotQA {name} must be a string list")
    return list(value)


def _validated_row(value: object) -> tuple[dict[str, Any], dict[str, Any]]:
    if not isinstance(value, dict):
        raise ValueError("HotpotQA row must be an object")
    task_id = str(value.get("_id") or "").strip()
    question = str(value.get("question") or "").strip()
    answer = str(value.get("answer") or "").strip()
    if not task_id or not question or not answer:
        raise ValueError("HotpotQA row requires _id, question, and answer")
    raw_context = value.get("context")
    if not isinstance(raw_context, list) or not raw_context:
        raise ValueError(f"HotpotQA task {task_id} requires context")
    context: list[list[object]] = []
    for paragraph in raw_context:
        if not isinstance(paragraph, list) or len(paragraph) != 2:
            raise ValueError(f"HotpotQA task {task_id} has invalid context")
        title = str(paragraph[0]).strip()
        sentences = _strings(paragraph[1], f"task {task_id} context sentences")
        if not title or not sentences:
            raise ValueError(f"HotpotQA task {task_id} has empty context")
        context.append([title, sentences])
    raw_facts = value.get("supporting_facts")
    if not isinstance(raw_facts, list) or not raw_facts:
        raise ValueError(f"HotpotQA task {task_id} requires supporting facts")
    supporting_facts: list[list[object]] = []
    for fact in raw_facts:
        if (
            not isinstance(fact, list)
            or len(fact) != 2
            or not isinstance(fact[1], int)
        ):
            raise ValueError(f"HotpotQA task {task_id} has invalid supporting facts")
        supporting_facts.append([str(fact[0]), int(fact[1])])
    task = {
        "id": task_id,
        "question": question,
        "context": context,
        "type": str(value.get("type") or "unknown"),
        "level": str(value.get("level") or "unknown"),
    }
    gold = {
        "id": task_id,
        "answer": answer,
        "supporting_facts": supporting_facts,
    }
    return task, gold


def _artifact_manifest(filename: str, content: bytes, count: int) -> dict[str, Any]:
    return {
        "file": filename,
        "record_count": count,
        "sha256": _sha256(content),
        "size_bytes": len(content),
    }


def _production_artifact_identity(
    *,
    filename: str,
    sha256: str,
    size_bytes: int,
    record_count: int,
) -> dict[str, Any]:
    return {
        "file": filename,
        "record_count": record_count,
        "sha256": sha256,
        "size_bytes": size_bytes,
    }


def _require_production_workload_identity(
    *,
    workload_ids: tuple[str, ...],
    tasks_artifact: object,
    gold_artifact: object,
) -> None:
    expected_tasks = _production_artifact_identity(
        filename="tasks.jsonl",
        sha256=HOTPOTQA_DEV_DISTRACTOR_TASKS_SHA256,
        size_bytes=HOTPOTQA_DEV_DISTRACTOR_TASKS_SIZE_BYTES,
        record_count=HOTPOTQA_DEV_DISTRACTOR_TASKS_RECORD_COUNT,
    )
    expected_gold = _production_artifact_identity(
        filename="gold.jsonl",
        sha256=HOTPOTQA_DEV_DISTRACTOR_GOLD_SHA256,
        size_bytes=HOTPOTQA_DEV_DISTRACTOR_GOLD_SIZE_BYTES,
        record_count=HOTPOTQA_DEV_DISTRACTOR_GOLD_RECORD_COUNT,
    )
    if (
        workload_ids != HOTPOTQA_DEV_DISTRACTOR_WORKLOAD_IDS
        or tasks_artifact != expected_tasks
        or gold_artifact != expected_gold
    ):
        raise ValueError("HotpotQA production-golden benchmark identity mismatch")


def _freeze_hotpotqa_benchmark(
    *,
    source_path: Path,
    output_dir: Path,
    sample_size: int,
    seed: str = DEFAULT_HOTPOTQA_SAMPLE_SEED,
    source_url: str,
    retrieval_url: str | None = None,
    evidence: dict[str, object],
    require_production_identity: bool,
) -> FrozenHotpotQABenchmark:
    source_path = Path(source_path)
    source_content = source_path.read_bytes()
    source_sha256 = _sha256(source_content)
    if require_production_identity:
        if source_sha256 != HOTPOTQA_DEV_DISTRACTOR_SOURCE_SHA256:
            raise ValueError("HotpotQA official source SHA-256 mismatch")
    try:
        raw_rows = json.loads(source_content)
    except json.JSONDecodeError as exc:
        raise ValueError("HotpotQA source is not valid JSON") from exc
    if not isinstance(raw_rows, list):
        raise ValueError("HotpotQA source must contain a list")
    if require_production_identity and len(raw_rows) != HOTPOTQA_DEV_DISTRACTOR_SOURCE_RECORD_COUNT:
        raise ValueError("HotpotQA official source record count mismatch")
    rows: list[tuple[dict[str, Any], dict[str, Any]]] = []
    seen: set[str] = set()
    for raw in raw_rows:
        task, gold = _validated_row(raw)
        task_id = str(task["id"])
        if task_id in seen:
            raise ValueError(f"duplicate HotpotQA task id: {task_id}")
        seen.add(task_id)
        rows.append((task, gold))
    if int(sample_size) <= 0 or int(sample_size) > len(rows):
        raise ValueError("sample_size must fit the available HotpotQA rows")
    normalized_seed = str(seed or "").strip()
    if not normalized_seed:
        raise ValueError("sample seed is required")
    selected = sorted(
        rows,
        key=lambda pair: hashlib.sha256(
            f"{normalized_seed}\0{pair[0]['id']}".encode("utf-8")
        ).hexdigest(),
    )[: int(sample_size)]
    tasks = [pair[0] for pair in selected]
    gold = [pair[1] for pair in selected]
    if require_production_identity and any(task["level"] != "hard" for task in tasks):
        raise ValueError("HotpotQA production-golden selection must contain only hard tasks")
    workload_ids = tuple(str(item["id"]) for item in tasks)
    tasks_content = _jsonl_bytes(tasks)
    gold_content = _jsonl_bytes(gold)
    tasks_artifact = _artifact_manifest("tasks.jsonl", tasks_content, len(tasks))
    gold_artifact = _artifact_manifest("gold.jsonl", gold_content, len(gold))
    if require_production_identity:
        _require_production_workload_identity(
            workload_ids=workload_ids,
            tasks_artifact=tasks_artifact,
            gold_artifact=gold_artifact,
        )
    manifest = {
        "schema_version": 2,
        "benchmark": "HotpotQA",
        "split": HOTPOTQA_DEV_DISTRACTOR_SPLIT,
        "license": HOTPOTQA_LICENSE,
        "evidence": evidence,
        "source": {
            "url": str(source_url),
            "canonical_url": str(source_url),
            "retrieval_url": str(retrieval_url or source_url),
            "sha256": source_sha256,
            "size_bytes": len(source_content),
            "record_count": len(raw_rows),
        },
        "selection": {
            "algorithm": "sha256_seeded_rank_v1",
            "sample_size": int(sample_size),
            "seed": normalized_seed,
        },
        "workload_ids": list(workload_ids),
        "model_input_policy": {
            "tasks_exclude": ["answer", "supporting_facts"],
            "gold_is_evaluator_only": True,
        },
        "artifacts": {
            "tasks": tasks_artifact,
            "gold": gold_artifact,
        },
    }
    manifest_content = (
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")
    output_dir = Path(output_dir)
    tasks_path = output_dir / "tasks.jsonl"
    gold_path = output_dir / "gold.jsonl"
    manifest_path = output_dir / "manifest.json"
    _write(tasks_path, tasks_content)
    _write(gold_path, gold_content)
    _write(manifest_path, manifest_content)
    return FrozenHotpotQABenchmark(
        manifest_path=manifest_path,
        tasks_path=tasks_path,
        gold_path=gold_path,
        manifest_sha256=_sha256(manifest_content),
        workload_ids=workload_ids,
        manifest=manifest,
        evidence=evidence,
        external_live_promotion_allowed=bool(
            evidence["external_live_promotion_allowed"]
        ),
    )


def freeze_hotpotqa_benchmark(
    *,
    source_path: Path,
    output_dir: Path,
    retrieval_url: str | None = None,
) -> FrozenHotpotQABenchmark:
    """Freeze the one strict, externally promotable HotpotQA golden workload."""

    if retrieval_url is not None and not _is_http_url(retrieval_url):
        raise ValueError("HotpotQA production retrieval URL must be HTTP(S)")

    return _freeze_hotpotqa_benchmark(
        source_path=source_path,
        output_dir=output_dir,
        sample_size=HOTPOTQA_DEV_DISTRACTOR_SAMPLE_SIZE,
        seed=DEFAULT_HOTPOTQA_SAMPLE_SEED,
        source_url=HOTPOTQA_CANONICAL_URL,
        retrieval_url=retrieval_url,
        evidence=_production_evidence(),
        require_production_identity=True,
    )


def freeze_hotpotqa_fixture_benchmark(
    *,
    source_path: Path,
    output_dir: Path,
    evidence: FixtureHotpotQAEvidence,
    sample_size: int = 50,
    seed: str = DEFAULT_HOTPOTQA_SAMPLE_SEED,
    source_url: str = "fixture://hotpotqa",
    retrieval_url: str | None = None,
) -> FrozenHotpotQABenchmark:
    """Freeze non-promotable test evidence through an explicit fixture API."""

    if not isinstance(evidence, FixtureHotpotQAEvidence):
        raise TypeError("fixture freeze requires FixtureHotpotQAEvidence")
    return _freeze_hotpotqa_benchmark(
        source_path=source_path,
        output_dir=output_dir,
        sample_size=sample_size,
        seed=seed,
        source_url=source_url,
        retrieval_url=retrieval_url,
        evidence=evidence.payload,
        require_production_identity=False,
    )


def _read_manifest(manifest_path: Path) -> tuple[bytes, dict[str, Any]]:
    manifest_content = manifest_path.read_bytes()
    try:
        manifest = json.loads(manifest_content)
    except json.JSONDecodeError as exc:
        raise ValueError("HotpotQA manifest is not valid JSON") from exc
    if not isinstance(manifest, dict):
        raise ValueError("HotpotQA manifest must be an object")
    return manifest_content, manifest


def _artifact_path_and_content(
    *,
    manifest_path: Path,
    name: str,
    spec: object,
    read_content: bool,
) -> tuple[Path, bytes | None]:
    if not isinstance(spec, dict):
        raise ValueError(f"HotpotQA {name} artifact manifest is missing")
    filename = str(spec.get("file") or "")
    relative = Path(filename)
    if not filename or relative.is_absolute() or ".." in relative.parts:
        raise ValueError(f"HotpotQA {name} artifact path is invalid")
    sha256 = str(spec.get("sha256") or "")
    if len(sha256) != 64 or any(character not in "0123456789abcdef" for character in sha256):
        raise ValueError(f"HotpotQA {name} artifact SHA-256 metadata is invalid")
    if int(spec.get("size_bytes") or -1) < 0:
        raise ValueError(f"HotpotQA {name} artifact size metadata is invalid")
    if int(spec.get("record_count") or -1) <= 0:
        raise ValueError(f"HotpotQA {name} artifact count metadata is invalid")
    path = manifest_path.parent / relative
    if not read_content:
        return path, None
    content = path.read_bytes()
    if _sha256(content) != sha256:
        raise ValueError(f"HotpotQA {name} artifact SHA-256 mismatch")
    if len(content) != int(spec["size_bytes"]):
        raise ValueError(f"HotpotQA {name} artifact size mismatch")
    return path, content


def _manifest_evidence(
    manifest: dict[str, Any], tasks: list[dict[str, Any]]
) -> dict[str, object]:
    raw_evidence = manifest.get("evidence")
    source = manifest.get("source")
    selection = manifest.get("selection")
    artifacts = manifest.get("artifacts")
    workload_ids = tuple(str(item) for item in manifest.get("workload_ids") or ())
    workload_identity_matches = False
    if isinstance(artifacts, dict):
        try:
            _require_production_workload_identity(
                workload_ids=workload_ids,
                tasks_artifact=artifacts.get("tasks"),
                gold_artifact=artifacts.get("gold"),
            )
        except ValueError:
            pass
        else:
            workload_identity_matches = True
    production_identity = (
        manifest.get("benchmark") == "HotpotQA"
        and manifest.get("split") == HOTPOTQA_DEV_DISTRACTOR_SPLIT
        and manifest.get("license") == HOTPOTQA_LICENSE
        and isinstance(source, dict)
        and source.get("url") == HOTPOTQA_CANONICAL_URL
        and source.get("canonical_url") == HOTPOTQA_CANONICAL_URL
        and _is_http_url(source.get("retrieval_url"))
        and source.get("sha256") == HOTPOTQA_DEV_DISTRACTOR_SOURCE_SHA256
        and source.get("size_bytes") == HOTPOTQA_DEV_DISTRACTOR_SOURCE_SIZE_BYTES
        and source.get("record_count") == HOTPOTQA_DEV_DISTRACTOR_SOURCE_RECORD_COUNT
        and isinstance(selection, dict)
        and selection.get("algorithm") == "sha256_seeded_rank_v1"
        and selection.get("seed") == DEFAULT_HOTPOTQA_SAMPLE_SEED
        and selection.get("sample_size") == HOTPOTQA_DEV_DISTRACTOR_SAMPLE_SIZE
        and len(tasks) == HOTPOTQA_DEV_DISTRACTOR_SAMPLE_SIZE
        and all(task.get("level") == "hard" for task in tasks)
        and workload_identity_matches
    )
    if raw_evidence is None and production_identity:
        return _production_evidence()
    if raw_evidence is None:
        raise ValueError("HotpotQA production-golden benchmark identity mismatch")
    if not isinstance(raw_evidence, dict):
        raise ValueError("HotpotQA benchmark evidence class is missing")
    evidence_class = str(raw_evidence.get("class") or "")
    if evidence_class == "production_golden":
        if raw_evidence != _production_evidence() or not production_identity:
            raise ValueError("HotpotQA production-golden benchmark identity mismatch")
        return _production_evidence()
    if evidence_class == "fixture":
        evidence = FixtureHotpotQAEvidence(
            fixture_id=str(raw_evidence.get("fixture_id") or ""),
            purpose=str(raw_evidence.get("purpose") or ""),
        ).payload
        if raw_evidence != evidence:
            raise ValueError("HotpotQA fixture evidence is invalid")
        return evidence
    raise ValueError("HotpotQA benchmark evidence class is invalid")


def load_hotpotqa_model_execution_benchmark(
    manifest_path: Path,
) -> FrozenHotpotQAModelExecutionBenchmark:
    """Load model-visible tasks while validating, but never opening, gold bytes."""

    manifest_path = Path(manifest_path)
    manifest_content, manifest = _read_manifest(manifest_path)
    artifacts = manifest.get("artifacts")
    workload_ids = tuple(str(item) for item in manifest.get("workload_ids") or ())
    if not isinstance(artifacts, dict) or not workload_ids:
        raise ValueError("HotpotQA manifest is incomplete")
    tasks_path, tasks_content = _artifact_path_and_content(
        manifest_path=manifest_path,
        name="tasks",
        spec=artifacts.get("tasks"),
        read_content=True,
    )
    _artifact_path_and_content(
        manifest_path=manifest_path,
        name="gold",
        spec=artifacts.get("gold"),
        read_content=False,
    )
    assert tasks_content is not None
    try:
        tasks = [json.loads(line) for line in tasks_content.decode("utf-8").splitlines()]
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("HotpotQA tasks artifact is invalid JSONL") from exc
    task_spec = artifacts["tasks"]
    gold_spec = artifacts["gold"]
    if len(tasks) != int(task_spec["record_count"]):
        raise ValueError("HotpotQA tasks artifact count mismatch")
    if int(gold_spec["record_count"]) != len(workload_ids):
        raise ValueError("HotpotQA gold artifact count metadata mismatch")
    if any(not isinstance(task, dict) for task in tasks):
        raise ValueError("HotpotQA tasks artifact rows must be objects")
    if any({"answer", "supporting_facts"} & set(task) for task in tasks):
        raise ValueError("model task contains gold-only fields")
    if any(set(task) != {"id", "question", "context", "type", "level"} for task in tasks):
        raise ValueError("model task fields mismatch")
    task_ids = tuple(str(item.get("id") or "") for item in tasks)
    if task_ids != workload_ids:
        raise ValueError("frozen HotpotQA workload alignment mismatch")
    if len(set(workload_ids)) != len(workload_ids):
        raise ValueError("frozen HotpotQA workload IDs are not unique")
    evidence = _manifest_evidence(manifest, tasks)
    return FrozenHotpotQAModelExecutionBenchmark(
        manifest_path=manifest_path,
        tasks_path=tasks_path,
        manifest_sha256=_sha256(manifest_content),
        workload_ids=workload_ids,
        manifest=manifest,
        evidence=evidence,
        external_live_promotion_allowed=bool(
            evidence["external_live_promotion_allowed"]
        ),
    )


def load_frozen_hotpotqa_benchmark(manifest_path: Path) -> FrozenHotpotQABenchmark:
    manifest_path = Path(manifest_path)
    model_view = load_hotpotqa_model_execution_benchmark(manifest_path)
    manifest_content = manifest_path.read_bytes()
    manifest = model_view.manifest
    artifacts = manifest.get("artifacts")
    assert isinstance(artifacts, dict)
    gold_path, gold_content = _artifact_path_and_content(
        manifest_path=manifest_path,
        name="gold",
        spec=artifacts.get("gold"),
        read_content=True,
    )
    assert gold_content is not None
    try:
        gold = [json.loads(line) for line in gold_content.decode("utf-8").splitlines()]
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("HotpotQA gold artifact is invalid JSONL") from exc
    if len(gold) != int(artifacts["gold"]["record_count"]):
        raise ValueError("HotpotQA gold artifact count mismatch")
    if any(not isinstance(row, dict) for row in gold):
        raise ValueError("HotpotQA gold artifact rows must be objects")
    if any(set(item) != {"id", "answer", "supporting_facts"} for item in gold):
        raise ValueError("gold task fields mismatch")
    gold_ids = tuple(str(item.get("id") or "") for item in gold)
    if gold_ids != model_view.workload_ids:
        raise ValueError("frozen HotpotQA workload alignment mismatch")
    return FrozenHotpotQABenchmark(
        manifest_path=manifest_path,
        tasks_path=model_view.tasks_path,
        gold_path=gold_path,
        manifest_sha256=_sha256(manifest_content),
        workload_ids=model_view.workload_ids,
        manifest=manifest,
        evidence=model_view.evidence,
        external_live_promotion_allowed=model_view.external_live_promotion_allowed,
    )
