from __future__ import annotations

import ast
import hashlib
import json
import platform
import re
import subprocess
from pathlib import Path
from typing import Any

from getinfo.dossiers.models import DossierHypothesis
from getinfo.dossiers.repository import SQLDossierRepository
from getinfo.dossiers.service import DossierService
from getinfo.experiments.lifecycle_models import ExperimentLifecycleRequest
from getinfo.experiments.models import (
    ArtifactRef,
    ComputeBudget,
    DatasetInput,
    DatasetManifest,
    EnvironmentManifest,
    MetricSpec,
    VariantManifest,
)
from getinfo.utils import utc_now


class DomainExecutionSpecError(ValueError):
    """A domain blueprint cannot be compiled without changing its meaning."""


class UnsafeDomainExecutionSpecError(DomainExecutionSpecError):
    """A generated program exceeds the local bounded-execution policy."""


_ALLOWED_IMPORTS = {
    "collections",
    "functools",
    "hashlib",
    "itertools",
    "json",
    "math",
    "re",
    "statistics",
    "sys",
}
_FORBIDDEN_NAMES = {
    "__import__",
    "breakpoint",
    "compile",
    "eval",
    "exec",
    "globals",
    "input",
    "locals",
}
_FORBIDDEN_ATTRIBUTES = {
    "connect",
    "fork",
    "kill",
    "popen",
    "remove",
    "rename",
    "replace",
    "rmdir",
    "socket",
    "spawn",
    "system",
    "unlink",
}
_RESERVED_CANARY_METRIC = "evidence_integrity_accuracy"


def _stable_id(prefix: str, *parts: str) -> str:
    digest = hashlib.sha256("\0".join(parts).encode("utf-8")).hexdigest()[:24]
    return f"{prefix}_{digest}"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _artifact(path: Path, *, run_id: str, media_type: str) -> ArtifactRef:
    return ArtifactRef(
        content_sha256=_sha256(path),
        location=str(path),
        producer_run_id=run_id,
        media_type=media_type,
        size_bytes=path.stat().st_size,
    )


def _repository_commit(repository_root: Path) -> str:
    result = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repository_root,
        capture_output=True,
        text=True,
        check=False,
    )
    value = result.stdout.strip().lower()
    if result.returncode == 0 and len(value) in {40, 64} and all(
        character in "0123456789abcdef" for character in value
    ):
        return value
    release_commit = repository_root / "RELEASE_COMMIT"
    if release_commit.is_file():
        value = release_commit.read_text(encoding="utf-8").strip().lower()
        if len(value) in {40, 64} and all(
            character in "0123456789abcdef" for character in value
        ):
            return value
    raise DomainExecutionSpecError("immutable_repository_commit_missing")


def _dependency_lock(repository_root: Path) -> Path:
    for name in ("uv.lock", "poetry.lock", "requirements.lock", "pyproject.toml"):
        candidate = repository_root / name
        if candidate.is_file():
            return candidate
    raise DomainExecutionSpecError("dependency_lock_missing")


def _open_argument_index(node: ast.Call) -> int | None:
    if not node.args:
        return None
    value = node.args[0]
    if not isinstance(value, ast.Subscript):
        return None
    if not (
        isinstance(value.value, ast.Attribute)
        and isinstance(value.value.value, ast.Name)
        and value.value.value.id == "sys"
        and value.value.attr == "argv"
    ):
        return None
    index = value.slice
    if isinstance(index, ast.Constant) and isinstance(index.value, int):
        return int(index.value)
    return None


def _validate_open_call(node: ast.Call) -> None:
    index = _open_argument_index(node)
    if index not in {1, 2}:
        raise UnsafeDomainExecutionSpecError(
            "program may only open sys.argv[1] for input and sys.argv[2] for output"
        )
    mode = "r"
    if len(node.args) >= 2 and isinstance(node.args[1], ast.Constant):
        mode = str(node.args[1].value)
    for keyword in node.keywords:
        if keyword.arg == "mode" and isinstance(keyword.value, ast.Constant):
            mode = str(keyword.value.value)
    if index == 1 and mode not in {"r", "rt"}:
        raise UnsafeDomainExecutionSpecError("dataset input must be read-only")
    if index == 2 and mode not in {"w", "wt", "x", "xt"}:
        raise UnsafeDomainExecutionSpecError("metrics output must be write-only")


def validate_domain_program(source: str, *, metric_name: str) -> str:
    source = str(source or "")
    if not source.strip():
        raise DomainExecutionSpecError("domain program is empty")
    if len(source) > 20_000:
        raise UnsafeDomainExecutionSpecError("domain program exceeds 20000 characters")
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        raise DomainExecutionSpecError(f"domain program syntax error: {exc.msg}") from exc
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules = {alias.name.split(".", 1)[0] for alias in node.names}
            denied = sorted(modules - _ALLOWED_IMPORTS)
            if denied:
                raise UnsafeDomainExecutionSpecError(
                    "non-allowlisted import: " + ", ".join(denied)
                )
        elif isinstance(node, ast.ImportFrom):
            module = str(node.module or "").split(".", 1)[0]
            if module not in _ALLOWED_IMPORTS:
                raise UnsafeDomainExecutionSpecError(
                    f"non-allowlisted import: {module or '<relative>'}"
                )
        elif isinstance(node, ast.Name) and node.id in _FORBIDDEN_NAMES:
            raise UnsafeDomainExecutionSpecError(f"forbidden name: {node.id}")
        elif isinstance(node, ast.Attribute):
            lowered = node.attr.lower()
            if node.attr.startswith("__") or lowered in _FORBIDDEN_ATTRIBUTES:
                raise UnsafeDomainExecutionSpecError(
                    f"forbidden attribute: {node.attr}"
                )
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id == "open":
                _validate_open_call(node)
    if "sys.argv[1]" not in source or "sys.argv[2]" not in source:
        raise DomainExecutionSpecError(
            "domain program must use the declared dataset and metrics paths"
        )
    if metric_name not in source:
        raise DomainExecutionSpecError(
            f"domain program does not emit declared metric {metric_name}"
        )
    return source


def _dataset_payload(
    *,
    blueprint: dict[str, Any],
    spec: dict[str, Any],
    evidence: list[dict[str, Any]],
) -> tuple[dict[str, Any], tuple[str, ...]]:
    dataset = spec.get("dataset")
    if not isinstance(dataset, dict):
        raise DomainExecutionSpecError("domain dataset specification is missing")
    raw_cases = dataset.get("cases")
    if not isinstance(raw_cases, list) or len(raw_cases) < 2:
        raise DomainExecutionSpecError("domain dataset requires at least two frozen cases")
    evidence_by_id = {str(item["evidence_id"]): item for item in evidence}
    cases: list[dict[str, Any]] = []
    workload_ids: list[str] = []
    for raw_case in raw_cases:
        if not isinstance(raw_case, dict):
            raise DomainExecutionSpecError("domain dataset case must be an object")
        workload_id = str(raw_case.get("workload_id") or "").strip()
        evidence_id = str(raw_case.get("evidence_id") or "").strip()
        anchor = str(raw_case.get("evidence_anchor") or "").strip()
        if not workload_id or workload_id in workload_ids:
            raise DomainExecutionSpecError("domain workload ids must be non-empty and unique")
        item = evidence_by_id.get(evidence_id)
        if item is None:
            raise DomainExecutionSpecError(
                f"domain case references unresolved evidence: {evidence_id or '<empty>'}"
            )
        if len(anchor) < 8 or anchor not in str(item.get("text") or ""):
            raise DomainExecutionSpecError(
                f"domain case anchor is not an exact stored-evidence substring: {workload_id}"
            )
        workload_ids.append(workload_id)
        cases.append(
            {
                "workload_id": workload_id,
                "evidence_id": evidence_id,
                "document_id": str(item["document_id"]),
                "chunk_id": str(item["chunk_id"]),
                "source_url": str(item.get("source_url") or ""),
                "source_text_sha256": str(item["text_sha256"]),
                "source_text": str(item.get("text") or ""),
                "evidence_anchor": anchor,
                "annotation": raw_case.get("annotation"),
            }
        )
    payload = {
        "schema_version": 1,
        "kind": "topic_bound_domain_experiment",
        "topic_id": str(blueprint["topic_id"]),
        "source_blueprint_id": str(blueprint["id"]),
        "cases": cases,
        "provenance": {
            "kind": str(dataset.get("provenance_kind") or "curated"),
            "evidence_ids": list(dict.fromkeys(case["evidence_id"] for case in cases)),
            "source_urls": list(dict.fromkeys(case["source_url"] for case in cases)),
            "generation_provenance": str(dataset.get("generation_provenance") or ""),
        },
    }
    return payload, tuple(workload_ids)


def _write_inputs(
    *,
    input_dir: Path,
    dataset_payload: dict[str, Any],
    baseline_program: str,
    candidate_program: str,
) -> tuple[Path, Path, Path]:
    input_dir.mkdir(parents=True, exist_ok=True)
    dataset_path = input_dir / "dataset.json"
    baseline_path = input_dir / "baseline.py"
    candidate_path = input_dir / "candidate.py"
    dataset_path.write_text(
        json.dumps(dataset_payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    baseline_path.write_text(baseline_program, encoding="utf-8")
    candidate_path.write_text(candidate_program, encoding="utf-8")
    return dataset_path, baseline_path, candidate_path


def _dossier_hypothesis(
    connection: Any,
    *,
    blueprint: dict[str, Any],
    spec: dict[str, Any],
    evidence: list[dict[str, Any]],
) -> tuple[DossierHypothesis, Any]:
    repository = SQLDossierRepository(connection, dialect="sqlite")
    service = DossierService(
        repository,
        actor_type="system",
        actor_id="domain_experiment_request_builder",
    )
    blueprint_id = str(blueprint["id"])
    evidence_ids = tuple(dict.fromkeys(str(item["evidence_id"]) for item in evidence))
    evidence_pack_id = hashlib.sha256("\0".join(evidence_ids).encode("utf-8")).hexdigest()[:12]
    slug = re.sub(
        r"[^a-z0-9]+",
        "-",
        f"domain-experiment-{blueprint_id}-{evidence_pack_id}".lower(),
    ).strip("-")
    dossier = repository.get_by_slug(slug)
    statement = str(spec.get("hypothesis_statement") or "").strip()
    if len(statement) < 40:
        raise DomainExecutionSpecError("domain hypothesis statement is not specific enough")
    if dossier is None:
        dossier = service.create(
            slug=slug,
            title=str(blueprint.get("title") or "Domain experiment"),
            thesis=statement,
            priority="p0",
            privacy_scope="public",
            primary_topic_id=str(blueprint["topic_id"]),
            maturity="experiment_candidate",
            raw={
                "source_blueprint_id": blueprint_id,
                "scope": "topic_bound_domain_hypothesis",
            },
        )
    for item in evidence:
        service.attach_evidence(
            dossier.id,
            evidence_id=str(item["evidence_id"]),
            evidence_type="document_chunk",
            ref_type="source_document",
            ref_id=str(item["document_id"]),
            source_document_id=str(item["document_id"]),
            document_chunk_id=str(item["chunk_id"]),
            relation_type="supports",
            claim_type="fact",
            confidence=0.9,
            privacy_scope=str(item["privacy_scope"]),
            raw={
                "source_blueprint_id": blueprint_id,
                "source_url": str(item.get("source_url") or ""),
                "text_sha256": str(item["text_sha256"]),
            },
        )
    now = utc_now()
    hypothesis = DossierHypothesis(
        id=_stable_id("dossier_hypothesis", blueprint_id, evidence_pack_id),
        dossier_id=dossier.id,
        question_id=None,
        title=str(blueprint.get("title") or "Topic-bound domain hypothesis"),
        statement=statement,
        status="active",
        confidence=float(spec.get("confidence") or 0.5),
        falsification_criteria=str(spec.get("falsification_criteria") or ""),
        evidence_ids=evidence_ids,
        version=1,
        created_at=now,
        updated_at=now,
        raw={
            "source_blueprint_id": blueprint_id,
            "target_hypothesis_ids": list(blueprint.get("target_hypothesis_ids") or []),
            "scope": "topic_bound_domain_hypothesis",
        },
    )
    hypothesis = repository.add_hypothesis(hypothesis)
    return hypothesis, service.snapshot(dossier.id)


def build_domain_lifecycle_request(
    connection: Any,
    *,
    run_id: str,
    blueprint: dict[str, Any],
    spec: dict[str, Any],
    evidence: list[dict[str, Any]],
    input_dir: Path,
    repository_root: Path,
) -> ExperimentLifecycleRequest:
    if str(spec.get("status") or "").strip().lower() != "ready":
        blocker = str(spec.get("blocker") or "domain execution spec is not ready")
        raise DomainExecutionSpecError(f"domain_execution_spec_blocked:{blocker}")
    if not evidence:
        raise DomainExecutionSpecError("domain execution spec has no resolved evidence")
    if any(str(item.get("privacy_scope") or "") != "public" for item in evidence):
        raise DomainExecutionSpecError("private_domain_evidence_requires_human_approval")
    metric_value = spec.get("metric")
    if not isinstance(metric_value, dict):
        raise DomainExecutionSpecError("domain metric specification is missing")
    metric_name = str(metric_value.get("name") or "").strip()
    if not metric_name or metric_name == _RESERVED_CANARY_METRIC:
        raise DomainExecutionSpecError("domain metric must be topic-specific")
    baseline_program = validate_domain_program(
        str(spec.get("baseline_program") or ""),
        metric_name=metric_name,
    )
    candidate_program = validate_domain_program(
        str(spec.get("candidate_program") or ""),
        metric_name=metric_name,
    )
    if hashlib.sha256(baseline_program.encode("utf-8")).digest() == hashlib.sha256(
        candidate_program.encode("utf-8")
    ).digest():
        raise DomainExecutionSpecError("baseline and candidate programs are identical")
    dataset_payload, workload_ids = _dataset_payload(
        blueprint=blueprint,
        spec=spec,
        evidence=evidence,
    )
    minimum_samples = int(metric_value.get("minimum_samples") or len(workload_ids))
    if minimum_samples > len(workload_ids):
        raise DomainExecutionSpecError("metric minimum_samples exceeds frozen workload count")
    falsification = str(spec.get("falsification_criteria") or "").strip()
    if len(falsification) < 30 or metric_name not in falsification:
        raise DomainExecutionSpecError(
            "falsification criteria must name the domain metric and rejection threshold"
        )
    promotion_threshold = float(metric_value.get("promotion_threshold") or 0.0)
    executable_falsification = (
        f"candidate {metric_name} improvement below {promotion_threshold}"
    )
    dataset_path, baseline_path, candidate_path = _write_inputs(
        input_dir=input_dir,
        dataset_payload=dataset_payload,
        baseline_program=baseline_program,
        candidate_program=candidate_program,
    )
    hypothesis, snapshot = _dossier_hypothesis(
        connection,
        blueprint=blueprint,
        spec={**spec, "falsification_criteria": executable_falsification},
        evidence=evidence,
    )
    dataset_spec = dict(spec["dataset"])
    provenance_kind = str(dataset_spec.get("provenance_kind") or "curated").lower()
    if provenance_kind not in {"captured", "curated", "observed", "recorded"}:
        raise DomainExecutionSpecError("domain dataset provenance must be real, not synthetic")
    dataset = DatasetManifest(
        manifest_id=_stable_id("dataset_manifest", str(blueprint["id"]), _sha256(dataset_path)),
        name=str(dataset_spec.get("name") or "Topic-bound observed evidence dataset"),
        inputs=(
            DatasetInput(
                logical_name="dataset.json",
                artifact=_artifact(dataset_path, run_id=run_id, media_type="application/json"),
            ),
        ),
        license_id=str(dataset_spec.get("license_id") or "source-scoped-research-only"),
        privacy_class="public",
        split_definition=str(dataset_spec.get("split_definition") or "Frozen complete enumeration"),
        sampling_method=str(dataset_spec.get("sampling_method") or "Deterministic source-bound selection"),
        generation_provenance=str(dataset_spec.get("generation_provenance") or "Stored public source chunks"),
        provenance_kind=provenance_kind,
        workload_ids=workload_ids,
    )
    environment = EnvironmentManifest(
        manifest_id=_stable_id("environment_manifest", str(blueprint["id"])),
        git_commit=_repository_commit(repository_root),
        dependency_lock=_artifact(
            _dependency_lock(repository_root),
            run_id=run_id,
            media_type="text/plain",
        ),
        runtime="python3-stdlib",
        platform=f"{platform.system().lower()}-{platform.machine().lower()}",
        environment_variables=(("PYTHONHASHSEED", "0"),),
    )
    command = ("python", "{source}", "{dataset_dir}/dataset.json", "{metrics_path}")
    baseline = VariantManifest(
        variant_id=_stable_id("baseline_variant", str(blueprint["id"]), _sha256(baseline_path)),
        artifact=_artifact(baseline_path, run_id=run_id, media_type="text/x-python"),
        command=command,
        dataset_manifest_sha256=dataset.manifest_sha256,
        environment_manifest_sha256=environment.manifest_sha256,
    )
    candidate = VariantManifest(
        variant_id=_stable_id("candidate_variant", str(blueprint["id"]), _sha256(candidate_path)),
        artifact=_artifact(candidate_path, run_id=run_id, media_type="text/x-python"),
        command=command,
        dataset_manifest_sha256=dataset.manifest_sha256,
        environment_manifest_sha256=environment.manifest_sha256,
    )
    metric = MetricSpec(
        name=metric_name,
        direction=str(metric_value.get("direction") or "higher_is_better"),
        unit=str(metric_value.get("unit") or "proportion"),
        aggregation=str(metric_value.get("aggregation") or "mean"),
        baseline_value=float(metric_value.get("baseline_value") or 0.0),
        tolerance=float(metric_value.get("tolerance") or 0.0),
        minimum_samples=minimum_samples,
        uncertainty_method=str(metric_value.get("uncertainty_method") or "normal_95"),
        confidence_level=float(metric_value.get("confidence_level") or 0.95),
        promotion_threshold=promotion_threshold,
        role=str(metric_value.get("role") or "promotion"),
    )
    return ExperimentLifecycleRequest(
        contract_run_id=run_id,
        topic_id=str(blueprint["topic_id"]),
        source_snapshot_id=str(snapshot.id),
        source_snapshot_sha256=str(snapshot.content_sha256),
        hypothesis=hypothesis,
        tier="smoke_test",
        dataset=dataset,
        baseline=baseline,
        candidate=candidate,
        environment=environment,
        metrics=(metric,),
        budget=ComputeBudget(
            cpu_cores=1,
            gpu_count=0,
            memory_mb=512,
            disk_mb=128,
            wall_time_seconds=20,
            max_processes=4,
            network_allowed=False,
            max_cost_usd=0.0,
        ),
        validation_command=("getinfo-validate-metrics-v1",),
        safety_approval_class="local_bounded_ai_compiled",
    )


__all__ = [
    "DomainExecutionSpecError",
    "UnsafeDomainExecutionSpecError",
    "build_domain_lifecycle_request",
    "validate_domain_program",
]
