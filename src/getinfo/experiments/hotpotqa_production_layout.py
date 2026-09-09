"""Root-authorized filesystem handoff for the production HotpotQA experiment.

Prediction and evaluation run as different operating-system identities.  This
module stages their public inputs without gold, keeps gold in an evaluator-only
location, and re-verifies the signed prediction receipt before transferring
immutable prediction artifacts to the evaluator.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from getinfo.experiments.hotpotqa_authority import (
    IMPLEMENTATION_ONLY_ISOLATION_POLICY_SHA256,
    HotpotQAAuthority,
    HotpotQAAuthorityBlocked,
)
from getinfo.experiments.hotpotqa_benchmark import load_frozen_hotpotqa_benchmark
from getinfo.experiments.hotpotqa_experiment import (
    load_hotpotqa_experiment_request,
)
from getinfo.experiments.hotpotqa_isolation import HotpotQAIsolationPaths


LAYOUT_SCHEMA_VERSION = "hotpotqa-production-layout/v1"
TRANSFER_SCHEMA_VERSION = "hotpotqa-prediction-transfer/v1"
_MAX_TRANSFER_FILES = 16
_MAX_TRANSFER_BYTES = 128 * 1024 * 1024


class HotpotQAProductionLayoutBlocked(ValueError):
    """The production filesystem boundary could not be established honestly."""


@dataclass(frozen=True, slots=True)
class HotpotQAProductionSourceBundle:
    root: Path
    request_path: Path
    dependency_lock_path: Path
    benchmark_manifest_path: Path
    tasks_path: Path
    gold_path: Path
    request_id: str
    request_sha256: str
    benchmark_manifest_sha256: str
    tasks_sha256: str
    gold_sha256: str


@dataclass(frozen=True, slots=True)
class HotpotQAProductionLayout:
    run_root: Path
    prediction_root: Path
    evaluation_root: Path
    evaluator_private_root: Path
    authority_root: Path
    private_gold_path: Path
    provider_event_artifact_path: Path
    layout_receipt_path: Path
    transfer_receipt_path: Path
    dependency_lock_relative: Path
    prediction_uid: int
    prediction_gid: int
    evaluation_uid: int
    evaluation_gid: int

    @property
    def prediction_inputs(self) -> tuple[Path, ...]:
        return _public_input_paths(
            self.prediction_root,
            dependency_lock_relative=self.dependency_lock_relative,
        )

    @property
    def evaluation_inputs(self) -> tuple[Path, ...]:
        return _public_input_paths(
            self.evaluation_root,
            dependency_lock_relative=self.dependency_lock_relative,
        )

    def prediction_isolation_paths(
        self,
        *,
        secret_paths: tuple[Path, ...] = (),
    ) -> HotpotQAIsolationPaths:
        return HotpotQAIsolationPaths(
            evaluator_gold_path=self.private_gold_path,
            prediction_output_dir=self.prediction_root,
            evaluation_output_dir=self.evaluation_root,
            secret_paths=tuple(Path(path) for path in secret_paths),
            prediction_inputs=self.prediction_inputs,
            evaluation_inputs=self.evaluation_inputs,
        )

    def evaluation_isolation_paths(
        self,
        *,
        secret_paths: tuple[Path, ...] = (),
    ) -> HotpotQAIsolationPaths:
        transfer_inputs = _evaluation_transfer_inputs(self.evaluation_root)
        return HotpotQAIsolationPaths(
            evaluator_gold_path=self.private_gold_path,
            prediction_output_dir=self.prediction_root,
            evaluation_output_dir=self.evaluation_root,
            secret_paths=tuple(Path(path) for path in secret_paths),
            prediction_inputs=self.prediction_inputs,
            evaluation_inputs=(*self.evaluation_inputs, *transfer_inputs),
        )


@dataclass(frozen=True, slots=True)
class HotpotQAPredictionTransfer:
    transfer_receipt_path: Path
    transfer_receipt_sha256: str
    prediction_authority_receipt_path: Path
    prediction_authority_receipt_sha256: str
    prediction_worker_receipt_sha256: str
    execution_manifest_sha256: str
    transferred_files: tuple[Path, ...]


def _sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _canonical_bytes(value: object) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _require_root() -> None:
    if os.geteuid() != 0:
        raise HotpotQAProductionLayoutBlocked(
            "production HotpotQA layout requires the root authority"
        )


def _require_distinct_identities(
    *,
    prediction_uid: int,
    prediction_gid: int,
    evaluation_uid: int,
    evaluation_gid: int,
) -> None:
    values = (prediction_uid, prediction_gid, evaluation_uid, evaluation_gid)
    if any(isinstance(value, bool) or int(value) <= 0 for value in values):
        raise HotpotQAProductionLayoutBlocked(
            "production HotpotQA worker identities must be non-root"
        )
    if prediction_uid == evaluation_uid or prediction_gid == evaluation_gid:
        raise HotpotQAProductionLayoutBlocked(
            "prediction and evaluation identities must be distinct"
        )


def _absolute(path: Path, label: str) -> Path:
    candidate = Path(os.path.abspath(path))
    if not candidate.is_absolute():
        raise HotpotQAProductionLayoutBlocked(f"{label} must be absolute")
    return candidate


def _relative_regular_file(path: Path, *, root: Path, label: str) -> tuple[Path, bytes]:
    candidate = _absolute(path, label)
    lexical_root = _absolute(root, "source root")
    try:
        relative = candidate.relative_to(lexical_root)
    except ValueError as exc:
        raise HotpotQAProductionLayoutBlocked(
            f"{label} escapes the source root"
        ) from exc
    current = lexical_root
    if current.is_symlink():
        raise HotpotQAProductionLayoutBlocked(
            f"{label} path contains a symlink"
        )
    for component in relative.parts:
        current = current / component
        if current.is_symlink():
            raise HotpotQAProductionLayoutBlocked(
                f"{label} path contains a symlink"
            )
    try:
        metadata = candidate.lstat()
        content = candidate.read_bytes()
    except OSError as exc:
        raise HotpotQAProductionLayoutBlocked(f"{label} is unavailable") from exc
    if not stat.S_ISREG(metadata.st_mode):
        raise HotpotQAProductionLayoutBlocked(f"{label} must be a regular file")
    return relative, content


def _dependency_lock_path(request_path: Path, payload: dict[str, Any]) -> Path:
    environment = payload.get("production_environment")
    lock = environment.get("python_dependency_lock") if isinstance(environment, dict) else None
    uri = Path(str(lock.get("uri") or "")) if isinstance(lock, dict) else Path()
    if not uri.parts or uri.is_absolute() or ".." in uri.parts:
        raise HotpotQAProductionLayoutBlocked(
            "production HotpotQA dependency lock URI is invalid"
        )
    return request_path.parent / uri


def validate_hotpotqa_production_source_bundle(
    source_root: Path,
) -> HotpotQAProductionSourceBundle:
    """Validate the root-only source capsule before any worker-visible copy."""

    root = _absolute(source_root, "source root")
    if root.is_symlink() or not root.is_dir():
        raise HotpotQAProductionLayoutBlocked(
            "production HotpotQA source root must be a regular directory"
        )
    request_path = root / "experiment" / "request.json"
    try:
        request = load_hotpotqa_experiment_request(request_path)
    except (OSError, ValueError) as exc:
        raise HotpotQAProductionLayoutBlocked(
            f"production HotpotQA request validation failed: {exc}"
        ) from exc
    evidence = request.payload.get("evidence")
    if (
        not request.external_live_promotion_allowed
        or not isinstance(evidence, dict)
        or evidence.get("class") != "production_golden"
    ):
        raise HotpotQAProductionLayoutBlocked(
            "production HotpotQA source is not promotion-eligible golden evidence"
        )
    try:
        benchmark = load_frozen_hotpotqa_benchmark(
            request.benchmark_manifest_path
        )
    except (OSError, ValueError) as exc:
        raise HotpotQAProductionLayoutBlocked(
            f"production HotpotQA benchmark validation failed: {exc}"
        ) from exc
    lock_path = _dependency_lock_path(request_path, request.payload)
    request_relative, _ = _relative_regular_file(
        request_path,
        root=root,
        label="experiment request",
    )
    manifest_relative, manifest_content = _relative_regular_file(
        benchmark.manifest_path,
        root=root,
        label="benchmark manifest",
    )
    tasks_relative, tasks_content = _relative_regular_file(
        benchmark.tasks_path,
        root=root,
        label="benchmark tasks",
    )
    gold_relative, gold_content = _relative_regular_file(
        benchmark.gold_path,
        root=root,
        label="evaluator gold",
    )
    lock_relative, _ = _relative_regular_file(
        lock_path,
        root=root,
        label="dependency lock",
    )
    if request_relative != Path("experiment/request.json"):
        raise HotpotQAProductionLayoutBlocked(
            "production HotpotQA request path is not canonical"
        )
    if manifest_relative != Path("benchmark/manifest.json"):
        raise HotpotQAProductionLayoutBlocked(
            "production HotpotQA manifest path is not canonical"
        )
    if tasks_relative != Path("benchmark/tasks.jsonl"):
        raise HotpotQAProductionLayoutBlocked(
            "production HotpotQA tasks path is not canonical"
        )
    if gold_relative != Path("benchmark/gold.jsonl"):
        raise HotpotQAProductionLayoutBlocked(
            "production HotpotQA gold path is not canonical"
        )
    if not lock_relative.is_relative_to(Path("experiment")):
        raise HotpotQAProductionLayoutBlocked(
            "production HotpotQA dependency lock escapes the experiment capsule"
        )
    return HotpotQAProductionSourceBundle(
        root=root,
        request_path=request_path,
        dependency_lock_path=lock_path,
        benchmark_manifest_path=benchmark.manifest_path,
        tasks_path=benchmark.tasks_path,
        gold_path=benchmark.gold_path,
        request_id=request.request_id,
        request_sha256=request.request_sha256,
        benchmark_manifest_sha256=_sha256(manifest_content),
        tasks_sha256=_sha256(tasks_content),
        gold_sha256=_sha256(gold_content),
    )


def _layout_paths(
    root: Path,
    *,
    dependency_lock_relative: Path,
    prediction_uid: int,
    prediction_gid: int,
    evaluation_uid: int,
    evaluation_gid: int,
) -> HotpotQAProductionLayout:
    return HotpotQAProductionLayout(
        run_root=root,
        prediction_root=root / "prediction",
        evaluation_root=root / "evaluation",
        evaluator_private_root=root / "evaluator-private",
        authority_root=root / "authority",
        private_gold_path=root / "evaluator-private" / "gold.jsonl",
        provider_event_artifact_path=root / "authority" / "provider-events.json",
        layout_receipt_path=root / "authority" / "layout.json",
        transfer_receipt_path=root / "authority" / "prediction-transfer.json",
        dependency_lock_relative=dependency_lock_relative,
        prediction_uid=prediction_uid,
        prediction_gid=prediction_gid,
        evaluation_uid=evaluation_uid,
        evaluation_gid=evaluation_gid,
    )


def _public_input_paths(
    phase_root: Path,
    *,
    dependency_lock_relative: Path,
) -> tuple[Path, ...]:
    return (
        phase_root / "benchmark" / "manifest.json",
        phase_root / "benchmark" / "tasks.jsonl",
        phase_root / "experiment" / "request.json",
        phase_root / dependency_lock_relative,
    )


def _mkdir_owned(path: Path, *, mode: int, uid: int, gid: int) -> None:
    path.mkdir(parents=False, exist_ok=False)
    os.chown(path, uid, gid, follow_symlinks=False)
    os.chmod(path, mode, follow_symlinks=False)


def _write_owned(
    path: Path,
    content: bytes,
    *,
    mode: int,
    uid: int,
    gid: int,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(
        path,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
        0o600,
    )
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
    except Exception:
        try:
            os.close(descriptor)
        except OSError:
            pass
        raise
    os.chown(path, uid, gid, follow_symlinks=False)
    os.chmod(path, mode, follow_symlinks=False)


def _configure_public_tree(
    *,
    phase_root: Path,
    phase_uid: int,
    phase_gid: int,
    source: HotpotQAProductionSourceBundle,
) -> None:
    _mkdir_owned(phase_root, mode=0o700, uid=phase_uid, gid=phase_gid)
    public_directories: list[Path] = []
    for relative in (
        Path("benchmark"),
        Path("experiment"),
        source.dependency_lock_path.relative_to(source.root).parent,
    ):
        directory = phase_root / relative
        if directory.exists():
            public_directories.append(directory)
            continue
        directory.mkdir(parents=True, exist_ok=False)
        public_directories.append(directory)
    source_files = (
        source.benchmark_manifest_path,
        source.tasks_path,
        source.request_path,
        source.dependency_lock_path,
    )
    for source_path in source_files:
        relative, content = _relative_regular_file(
            source_path,
            root=source.root,
            label=f"public input {source_path.name}",
        )
        _write_owned(
            phase_root / relative,
            content,
            mode=0o440,
            uid=0,
            gid=phase_gid,
        )
    # Freeze directories only after every root-authorized copy is in place.
    # This also makes the order explicit: workers never receive a writable
    # benchmark or experiment subtree.
    for directory in sorted(
        set(public_directories),
        key=lambda item: len(item.parts),
        reverse=True,
    ):
        os.chown(directory, 0, phase_gid, follow_symlinks=False)
        os.chmod(directory, 0o550, follow_symlinks=False)


def stage_hotpotqa_production_layout(
    *,
    source_root: Path,
    run_root: Path,
    prediction_uid: int,
    prediction_gid: int,
    evaluation_uid: int,
    evaluation_gid: int,
) -> HotpotQAProductionLayout:
    """Create a new, non-overwriting two-identity production run layout."""

    _require_root()
    _require_distinct_identities(
        prediction_uid=prediction_uid,
        prediction_gid=prediction_gid,
        evaluation_uid=evaluation_uid,
        evaluation_gid=evaluation_gid,
    )
    source = validate_hotpotqa_production_source_bundle(source_root)
    target = _absolute(run_root, "run root")
    if target.exists() or target.is_symlink():
        raise HotpotQAProductionLayoutBlocked(
            "production HotpotQA run root already exists"
        )
    if target.is_relative_to(source.root) or source.root.is_relative_to(target):
        raise HotpotQAProductionLayoutBlocked(
            "production HotpotQA source and run roots must be disjoint"
        )
    parent = target.parent
    if parent.is_symlink() or not parent.is_dir():
        raise HotpotQAProductionLayoutBlocked(
            "production HotpotQA run parent is unavailable or unsafe"
        )
    dependency_relative = source.dependency_lock_path.relative_to(source.root)
    staging_root = Path(
        tempfile.mkdtemp(prefix=f".{target.name}.staging-", dir=parent)
    )
    try:
        os.chown(staging_root, 0, 0, follow_symlinks=False)
        os.chmod(staging_root, 0o700, follow_symlinks=False)
        staging = _layout_paths(
            staging_root,
            dependency_lock_relative=dependency_relative,
            prediction_uid=prediction_uid,
            prediction_gid=prediction_gid,
            evaluation_uid=evaluation_uid,
            evaluation_gid=evaluation_gid,
        )
        final = _layout_paths(
            target,
            dependency_lock_relative=dependency_relative,
            prediction_uid=prediction_uid,
            prediction_gid=prediction_gid,
            evaluation_uid=evaluation_uid,
            evaluation_gid=evaluation_gid,
        )
        _configure_public_tree(
            phase_root=staging.prediction_root,
            phase_uid=prediction_uid,
            phase_gid=prediction_gid,
            source=source,
        )
        _configure_public_tree(
            phase_root=staging.evaluation_root,
            phase_uid=evaluation_uid,
            phase_gid=evaluation_gid,
            source=source,
        )
        _mkdir_owned(
            staging.evaluator_private_root,
            mode=0o710,
            uid=0,
            gid=evaluation_gid,
        )
        _, gold_content = _relative_regular_file(
            source.gold_path,
            root=source.root,
            label="evaluator gold",
        )
        _write_owned(
            staging.private_gold_path,
            gold_content,
            mode=0o440,
            uid=0,
            gid=evaluation_gid,
        )
        _mkdir_owned(staging.authority_root, mode=0o700, uid=0, gid=0)
        receipt = {
            "schema_version": LAYOUT_SCHEMA_VERSION,
            "request_id": source.request_id,
            "request_sha256": source.request_sha256,
            "benchmark_manifest_sha256": source.benchmark_manifest_sha256,
            "tasks_sha256": source.tasks_sha256,
            "gold_sha256": source.gold_sha256,
            "run_root": str(final.run_root),
            "prediction_root": str(final.prediction_root),
            "evaluation_root": str(final.evaluation_root),
            "private_gold_path": str(final.private_gold_path),
            "provider_event_artifact_path": str(
                final.provider_event_artifact_path
            ),
            "dependency_lock_relative": dependency_relative.as_posix(),
            "worker_gold_paths": [],
            "identities": {
                "prediction": {"uid": prediction_uid, "gid": prediction_gid},
                "evaluation": {"uid": evaluation_uid, "gid": evaluation_gid},
            },
            "public_input_sha256": {
                "benchmark/manifest.json": source.benchmark_manifest_sha256,
                "benchmark/tasks.jsonl": source.tasks_sha256,
                "experiment/request.json": _sha256(source.request_path.read_bytes()),
                dependency_relative.as_posix(): _sha256(
                    source.dependency_lock_path.read_bytes()
                ),
            },
        }
        _write_owned(
            staging.layout_receipt_path,
            json.dumps(receipt, ensure_ascii=False, indent=2, sort_keys=True).encode(
                "utf-8"
            )
            + b"\n",
            mode=0o600,
            uid=0,
            gid=0,
        )
        os.chmod(staging_root, 0o711, follow_symlinks=False)
        staging_root.replace(target)
        directory_descriptor = os.open(parent, os.O_RDONLY)
        try:
            os.fsync(directory_descriptor)
        finally:
            os.close(directory_descriptor)
        return final
    except Exception:
        if staging_root.exists() and not staging_root.is_symlink():
            shutil.rmtree(staging_root)
        raise


def load_hotpotqa_production_layout(run_root: Path) -> HotpotQAProductionLayout:
    """Reload and re-hash a staged layout without trusting caller-supplied paths."""

    _require_root()
    root = _absolute(run_root, "run root")
    if root.is_symlink() or not root.is_dir():
        raise HotpotQAProductionLayoutBlocked(
            "production HotpotQA run root is unavailable or unsafe"
        )
    receipt_path = root / "authority" / "layout.json"
    _relative, receipt_content = _relative_regular_file(
        receipt_path,
        root=root,
        label="production layout receipt",
    )
    try:
        receipt = json.loads(receipt_content)
    except json.JSONDecodeError as exc:
        raise HotpotQAProductionLayoutBlocked(
            "production HotpotQA layout receipt is invalid JSON"
        ) from exc
    if not isinstance(receipt, dict) or receipt.get("schema_version") != (
        LAYOUT_SCHEMA_VERSION
    ):
        raise HotpotQAProductionLayoutBlocked(
            "production HotpotQA layout receipt schema is invalid"
        )
    dependency_relative = Path(str(receipt.get("dependency_lock_relative") or ""))
    if (
        dependency_relative.is_absolute()
        or ".." in dependency_relative.parts
        or not dependency_relative.is_relative_to(Path("experiment"))
    ):
        raise HotpotQAProductionLayoutBlocked(
            "production HotpotQA layout dependency path is invalid"
        )
    identities = receipt.get("identities")
    prediction = identities.get("prediction") if isinstance(identities, dict) else None
    evaluation = identities.get("evaluation") if isinstance(identities, dict) else None
    if not isinstance(prediction, dict) or not isinstance(evaluation, dict):
        raise HotpotQAProductionLayoutBlocked(
            "production HotpotQA layout identities are missing"
        )
    try:
        prediction_uid = int(prediction["uid"])
        prediction_gid = int(prediction["gid"])
        evaluation_uid = int(evaluation["uid"])
        evaluation_gid = int(evaluation["gid"])
    except (KeyError, TypeError, ValueError) as exc:
        raise HotpotQAProductionLayoutBlocked(
            "production HotpotQA layout identities are invalid"
        ) from exc
    _require_distinct_identities(
        prediction_uid=prediction_uid,
        prediction_gid=prediction_gid,
        evaluation_uid=evaluation_uid,
        evaluation_gid=evaluation_gid,
    )
    layout = _layout_paths(
        root,
        dependency_lock_relative=dependency_relative,
        prediction_uid=prediction_uid,
        prediction_gid=prediction_gid,
        evaluation_uid=evaluation_uid,
        evaluation_gid=evaluation_gid,
    )
    expected_paths = {
        "run_root": layout.run_root,
        "prediction_root": layout.prediction_root,
        "evaluation_root": layout.evaluation_root,
        "private_gold_path": layout.private_gold_path,
        "provider_event_artifact_path": layout.provider_event_artifact_path,
    }
    if any(str(receipt.get(name) or "") != str(path) for name, path in expected_paths.items()):
        raise HotpotQAProductionLayoutBlocked(
            "production HotpotQA layout receipt path binding mismatch"
        )
    for label, directory in (
        ("prediction root", layout.prediction_root),
        ("evaluation root", layout.evaluation_root),
        ("evaluator private root", layout.evaluator_private_root),
        ("authority root", layout.authority_root),
    ):
        if directory.is_symlink() or not directory.is_dir():
            raise HotpotQAProductionLayoutBlocked(f"{label} is unavailable or unsafe")
    public_hashes = receipt.get("public_input_sha256")
    if not isinstance(public_hashes, dict):
        raise HotpotQAProductionLayoutBlocked(
            "production HotpotQA public input hashes are missing"
        )
    for phase_root in (layout.prediction_root, layout.evaluation_root):
        if (phase_root / "benchmark" / "gold.jsonl").exists() or (
            phase_root / "benchmark" / "gold.jsonl"
        ).is_symlink():
            raise HotpotQAProductionLayoutBlocked(
                "production HotpotQA worker root contains evaluator gold"
            )
        for path in _public_input_paths(
            phase_root,
            dependency_lock_relative=dependency_relative,
        ):
            relative, content = _relative_regular_file(
                path,
                root=phase_root,
                label="staged public input",
            )
            expected_sha256 = str(public_hashes.get(relative.as_posix()) or "")
            if _sha256(content) != expected_sha256:
                raise HotpotQAProductionLayoutBlocked(
                    "production HotpotQA public input hash mismatch"
                )
    _gold_relative, gold_content = _relative_regular_file(
        layout.private_gold_path,
        root=root,
        label="staged evaluator gold",
    )
    if _sha256(gold_content) != str(receipt.get("gold_sha256") or ""):
        raise HotpotQAProductionLayoutBlocked(
            "production HotpotQA private gold hash mismatch"
        )
    return layout


def _regular_files_under(root: Path) -> tuple[tuple[Path, bytes], ...]:
    if root.is_symlink() or not root.is_dir():
        raise HotpotQAProductionLayoutBlocked(
            "prediction execution directory is unavailable or unsafe"
        )
    files: list[tuple[Path, bytes]] = []
    total = 0
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise HotpotQAProductionLayoutBlocked(
                "prediction execution contains a symlink"
            )
        if path.is_dir():
            continue
        relative, content = _relative_regular_file(
            path,
            root=root,
            label="prediction execution artifact",
        )
        total += len(content)
        files.append((relative, content))
        if len(files) > _MAX_TRANSFER_FILES or total > _MAX_TRANSFER_BYTES:
            raise HotpotQAProductionLayoutBlocked(
                "prediction execution transfer exceeds the frozen limit"
            )
    if {relative.as_posix() for relative, _ in files} != {
        "direct.jsonl",
        "manifest.json",
        "react.jsonl",
    }:
        raise HotpotQAProductionLayoutBlocked(
            "prediction execution artifact set is not the frozen contract"
        )
    return tuple(files)


def _evaluation_transfer_inputs(evaluation_root: Path) -> tuple[Path, ...]:
    receipt = evaluation_root / "prediction-receipt.json"
    execution_root = evaluation_root / "execution"
    if not receipt.is_file() or receipt.is_symlink():
        raise HotpotQAProductionLayoutBlocked(
            "evaluation root has no verified prediction receipt"
        )
    files = _regular_files_under(execution_root)
    return (receipt, *(execution_root / relative for relative, _ in files))


def _receipt_payload(
    *,
    authority: HotpotQAAuthority,
    request_id: str,
) -> tuple[Path, str, dict[str, Any]]:
    try:
        record = authority.completed_phase_receipt(
            request_id=request_id,
            phase="prediction_without_gold",
        )
        payload = authority.verify_receipt(record.receipt_path)
    except HotpotQAAuthorityBlocked as exc:
        raise HotpotQAProductionLayoutBlocked(
            "signed prediction authority receipt is unavailable"
        ) from exc
    return record.receipt_path, record.receipt_sha256, payload


def transfer_hotpotqa_prediction_for_evaluation(
    *,
    layout: HotpotQAProductionLayout,
    authority: HotpotQAAuthority,
    request_id: str,
    request_sha256: str,
    job_bundle_sha256: str,
    evaluation_uid: int,
    evaluation_gid: int,
) -> HotpotQAPredictionTransfer:
    """Copy only authority-bound prediction artifacts into the evaluator root."""

    _require_root()
    authority.require_production_trust()
    if (
        evaluation_uid != layout.evaluation_uid
        or evaluation_gid != layout.evaluation_gid
    ):
        raise HotpotQAProductionLayoutBlocked(
            "evaluation identity does not match the staged layout"
        )
    destination_execution = layout.evaluation_root / "execution"
    destination_worker = layout.evaluation_root / "prediction-receipt.json"
    if (
        destination_execution.exists()
        or destination_execution.is_symlink()
        or destination_worker.exists()
        or destination_worker.is_symlink()
        or layout.transfer_receipt_path.exists()
        or layout.transfer_receipt_path.is_symlink()
    ):
        raise HotpotQAProductionLayoutBlocked(
            "evaluation root already contains a prediction transfer"
        )
    authority_path, authority_sha256, authority_payload = _receipt_payload(
        authority=authority,
        request_id=request_id,
    )
    expected = {
        "receipt_type": "hotpotqa_phase_authority",
        "phase": "prediction_without_gold",
        "request_id": request_id,
        "request_sha256": request_sha256,
        "job_bundle_sha256": job_bundle_sha256,
        "bundle_root": str(layout.prediction_root.resolve()),
        "state": "completed",
    }
    if any(authority_payload.get(key) != value for key, value in expected.items()):
        raise HotpotQAProductionLayoutBlocked(
            "prediction authority receipt binding mismatch"
        )
    isolation_sha256 = str(
        authority_payload.get("isolation_policy_sha256") or ""
    )
    if (
        isolation_sha256 == IMPLEMENTATION_ONLY_ISOLATION_POLICY_SHA256
        or len(isolation_sha256) != 64
    ):
        raise HotpotQAProductionLayoutBlocked(
            "prediction authority receipt lacks production isolation evidence"
        )
    worker_relative, worker_content = _relative_regular_file(
        layout.prediction_root / "prediction-receipt.json",
        root=layout.prediction_root,
        label="prediction worker receipt",
    )
    assert worker_relative == Path("prediction-receipt.json")
    worker_sha256 = _sha256(worker_content)
    if worker_sha256 != authority_payload.get("worker_receipt_sha256"):
        raise HotpotQAProductionLayoutBlocked(
            "prediction worker receipt hash does not match authority"
        )
    execution_files = _regular_files_under(layout.prediction_root / "execution")
    manifest_content = dict(execution_files)[Path("manifest.json")]
    manifest_sha256 = _sha256(manifest_content)
    if manifest_sha256 != authority_payload.get("result_artifact_sha256"):
        raise HotpotQAProductionLayoutBlocked(
            "prediction execution manifest hash does not match authority"
        )
    try:
        worker_payload = json.loads(worker_content)
    except json.JSONDecodeError as exc:
        raise HotpotQAProductionLayoutBlocked(
            "prediction worker receipt is invalid JSON"
        ) from exc
    if (
        not isinstance(worker_payload, dict)
        or worker_payload.get("phase") != "prediction_only"
        or worker_payload.get("status") != "completed"
        or worker_payload.get("execution_sha256") != manifest_sha256
    ):
        raise HotpotQAProductionLayoutBlocked(
            "prediction worker receipt does not bind the execution manifest"
        )
    destination_execution.mkdir()
    transferred: list[Path] = []
    for relative, content in execution_files:
        destination = destination_execution / relative
        _write_owned(
            destination,
            content,
            mode=0o440,
            uid=0,
            gid=evaluation_gid,
        )
        transferred.append(destination)
    os.chown(
        destination_execution,
        0,
        evaluation_gid,
        follow_symlinks=False,
    )
    os.chmod(destination_execution, 0o550, follow_symlinks=False)
    _write_owned(
        destination_worker,
        worker_content,
        mode=0o440,
        uid=0,
        gid=evaluation_gid,
    )
    transferred.append(destination_worker)
    transfer_body = {
        "schema_version": TRANSFER_SCHEMA_VERSION,
        "request_id": request_id,
        "request_sha256": request_sha256,
        "job_bundle_sha256": job_bundle_sha256,
        "prediction_root": str(layout.prediction_root),
        "evaluation_root": str(layout.evaluation_root),
        "prediction_authority_receipt_path": str(authority_path),
        "prediction_authority_receipt_sha256": authority_sha256,
        "prediction_worker_receipt_sha256": worker_sha256,
        "execution_manifest_sha256": manifest_sha256,
        "isolation_policy_sha256": isolation_sha256,
        "transferred_artifacts": [
            {
                "path": str(path.relative_to(layout.evaluation_root)),
                "sha256": _sha256(path.read_bytes()),
                "size_bytes": path.stat().st_size,
            }
            for path in transferred
        ],
    }
    transfer_content = (
        json.dumps(transfer_body, ensure_ascii=False, indent=2, sort_keys=True)
        + "\n"
    ).encode("utf-8")
    _write_owned(
        layout.transfer_receipt_path,
        transfer_content,
        mode=0o600,
        uid=0,
        gid=0,
    )
    return HotpotQAPredictionTransfer(
        transfer_receipt_path=layout.transfer_receipt_path,
        transfer_receipt_sha256=_sha256(transfer_content),
        prediction_authority_receipt_path=authority_path,
        prediction_authority_receipt_sha256=authority_sha256,
        prediction_worker_receipt_sha256=worker_sha256,
        execution_manifest_sha256=manifest_sha256,
        transferred_files=tuple(transferred),
    )


__all__ = [
    "HotpotQAPredictionTransfer",
    "HotpotQAProductionLayout",
    "HotpotQAProductionLayoutBlocked",
    "HotpotQAProductionSourceBundle",
    "stage_hotpotqa_production_layout",
    "transfer_hotpotqa_prediction_for_evaluation",
    "load_hotpotqa_production_layout",
    "validate_hotpotqa_production_source_bundle",
]
