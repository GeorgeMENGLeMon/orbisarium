from __future__ import annotations

import hashlib
import json
import os
import platform
import resource
import shutil
import signal
import subprocess
import sys
import sysconfig
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from filelock import FileLock

from getinfo.experiments.models import (
    ArtifactRef,
    ExperimentBlueprint,
    ExperimentFailure,
    ExperimentRun,
    MetricObservation,
    RunnerReceipt,
    canonical_sha256,
)


_SAFE_ENVIRONMENT_NAMES = {
    "GETINFO_EXPERIMENT_SANDBOX",
    "LANG",
    "LC_ALL",
    "OMP_NUM_THREADS",
    "OPENBLAS_NUM_THREADS",
    "PYTHONHASHSEED",
    "PYTHONNOUSERSITE",
    "TEMP",
    "TMP",
    "TMPDIR",
}
_PYTHON_COMMANDS = {"python", "python3", Path(sys.executable).name, sys.executable}
_BUILTIN_VALIDATION_COMMAND = ("getinfo-validate-metrics-v1",)


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _safe_id(value: str, name: str) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise ValueError(f"{name} is required")
    path = Path(normalized)
    if path.is_absolute() or ".." in path.parts or len(path.parts) != 1:
        raise ValueError(f"{name} must be a safe path segment")
    return normalized


def _artifact(path: Path, *, producer_run_id: str, media_type: str) -> ArtifactRef:
    content = path.read_bytes()
    return ArtifactRef(
        content_sha256=hashlib.sha256(content).hexdigest(),
        location=str(path),
        producer_run_id=producer_run_id,
        media_type=media_type,
        size_bytes=len(content),
    )


def _valid_git_commit(value: str) -> bool:
    return bool(
        len(value) in {40, 64}
        and all(character in "0123456789abcdef" for character in value)
    )


def _git_commit(repository_root: Path) -> str | None:
    proc = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repository_root,
        text=True,
        capture_output=True,
        check=False,
        timeout=5,
    )
    value = (proc.stdout or "").strip().lower()
    if proc.returncode == 0 and _valid_git_commit(value):
        return value
    marker = repository_root / "RELEASE_COMMIT"
    if marker.is_file():
        value = marker.read_text(encoding="utf-8").strip().lower()
        if _valid_git_commit(value):
            return value
    return None


def _platform_context() -> tuple[tuple[str, str], ...]:
    return (
        ("machine", platform.machine() or "unknown"),
        ("platform", platform.platform()),
        ("python", platform.python_version()),
        ("system", platform.system()),
    )


def _hardware_context() -> tuple[tuple[str, str], ...]:
    return (
        ("cpu_count", str(os.cpu_count() or 1)),
        ("machine", platform.machine() or "unknown"),
        ("processor", platform.processor() or "unknown"),
    )


def _preexec_limits(blueprint: ExperimentBlueprint):
    budget = blueprint.budget

    def apply_limits() -> None:
        cpu_seconds = max(1, int(budget.wall_time_seconds) + 1)
        resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds))
        file_bytes = int(budget.disk_mb) * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_FSIZE, (file_bytes, file_bytes))
        if hasattr(resource, "RLIMIT_NPROC"):
            resource.setrlimit(
                resource.RLIMIT_NPROC,
                (int(budget.max_processes), int(budget.max_processes)),
            )

    return apply_limits


def _resident_memory_kb(process_id: int) -> int:
    proc_status = Path(f"/proc/{process_id}/status")
    if proc_status.is_file():
        try:
            for line in proc_status.read_text(encoding="utf-8").splitlines():
                if line.startswith("VmRSS:"):
                    return int(line.split()[1])
        except (OSError, IndexError, ValueError):
            pass
    try:
        proc = subprocess.run(
            ["ps", "-o", "rss=", "-p", str(process_id)],
            text=True,
            capture_output=True,
            check=False,
            timeout=1,
        )
    except (OSError, subprocess.TimeoutExpired):
        return 0
    try:
        return int((proc.stdout or "").strip())
    except ValueError:
        return 0


def _resident_process_tree_memory_kb(process_id: int) -> int:
    try:
        proc = subprocess.run(
            ["ps", "-axo", "pid=,ppid=,rss="],
            text=True,
            capture_output=True,
            check=False,
            timeout=1,
        )
    except (OSError, subprocess.TimeoutExpired):
        return _resident_memory_kb(process_id)
    if proc.returncode != 0:
        return _resident_memory_kb(process_id)
    parents: dict[int, int] = {}
    rss_by_pid: dict[int, int] = {}
    for line in (proc.stdout or "").splitlines():
        try:
            pid_text, parent_text, rss_text = line.split()
            pid = int(pid_text)
            parents[pid] = int(parent_text)
            rss_by_pid[pid] = int(rss_text)
        except (TypeError, ValueError):
            continue
    descendants = {int(process_id)}
    changed = True
    while changed:
        changed = False
        for pid, parent in parents.items():
            if parent in descendants and pid not in descendants:
                descendants.add(pid)
                changed = True
    return sum(rss_by_pid.get(pid, 0) for pid in descendants)


def _terminate_process_group(process: subprocess.Popen[str]) -> None:
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def _runtime_read_roots() -> tuple[Path, ...]:
    candidates = {
        Path(sys.executable).resolve().parent,
        Path(sys.base_prefix).resolve(),
        Path(sys.prefix).resolve(),
    }
    for value in sysconfig.get_paths().values():
        if value:
            candidates.add(Path(value).resolve())
    for value in (
        "/System",
        "/Library/Apple",
        "/usr/lib",
        "/usr/lib64",
        "/lib",
        "/lib64",
        "/private/var/db/dyld",
        "/etc/ld.so.cache",
        "/dev/null",
    ):
        path = Path(value)
        if path.exists():
            candidates.add(path.resolve())
    return tuple(sorted(candidates, key=str))


def _bootstrap_source(
    *,
    read_roots: tuple[Path, ...],
    write_roots: tuple[Path, ...],
    violation_path: Path,
) -> str:
    read_payload = json.dumps([str(path.resolve()) for path in read_roots])
    write_payload = json.dumps([str(path.resolve()) for path in write_roots])
    violation_payload = json.dumps(str(violation_path.resolve()))
    return f"""import json, os, runpy, socket, sys

READ_ROOTS = tuple({read_payload})
WRITE_ROOTS = tuple({write_payload})
VIOLATION_PATH = {violation_payload}
VIOLATIONS = []
FLUSHING = False

def _within(path, roots):
    resolved = os.path.realpath(os.fspath(path))
    return any(resolved == root or resolved.startswith(root + os.sep) for root in roots)

def _record(event, detail):
    VIOLATIONS.append({{"event": str(event), "detail": str(detail)[:500]}})

def _deny(event, detail=""):
    _record(event, detail)
    raise PermissionError("operation denied by GetInformation experiment sandbox: " + str(event))

def _is_write_open(mode, flags):
    if isinstance(mode, str) and any(marker in mode for marker in ("w", "a", "x", "+")):
        return True
    if isinstance(flags, int):
        write_flags = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
        return bool(flags & write_flags)
    return False

def _audit(event, args):
    global FLUSHING
    if FLUSHING:
        return
    if (
        event == "subprocess.Popen"
        or event == "os.system"
        or event.startswith("os.posix_spawn")
        or event.startswith("os.spawn")
        or event.startswith("pty.spawn")
        or event.startswith("ctypes.")
        or event.startswith("socket.")
    ):
        _deny(event, args[:2])
    if event == "open" and args:
        path = args[0]
        if isinstance(path, int):
            return
        mode = args[1] if len(args) > 1 else None
        flags = args[2] if len(args) > 2 else None
        roots = WRITE_ROOTS if _is_write_open(mode, flags) else READ_ROOTS
        if not _within(path, roots):
            _deny("file_write_outside_sandbox" if roots is WRITE_ROOTS else "file_read_outside_sandbox", path)
    if event in ("os.listdir", "os.scandir") and args:
        path = args[0] or "."
        if not _within(path, READ_ROOTS):
            _deny("directory_read_outside_sandbox", path)
    if event == "os.chdir" and args and not _within(args[0], WRITE_ROOTS):
        _deny("chdir_outside_sandbox", args[0])
    if event in (
        "os.remove", "os.rmdir", "os.truncate", "os.chmod", "os.chown",
        "os.link", "os.symlink", "os.rename", "os.replace",
    ):
        for path in args[:2]:
            if isinstance(path, (str, bytes, os.PathLike)) and not _within(path, WRITE_ROOTS):
                _deny("filesystem_mutation_outside_sandbox", path)

def _deny_network(*args, **kwargs):
    _deny("network_operation", args[:2])

def _flush_violations():
    global FLUSHING
    FLUSHING = True
    try:
        with open(VIOLATION_PATH, "w", encoding="utf-8") as stream:
            json.dump(VIOLATIONS, stream, ensure_ascii=False, sort_keys=True)
    finally:
        FLUSHING = False

sys.addaudithook(_audit)
socket.socket = _deny_network
socket.create_connection = _deny_network
target = sys.argv[1]
sys.argv = [target, *sys.argv[2:]]
try:
    runpy.run_path(target, run_name="__main__")
finally:
    _flush_violations()
"""


def _sandbox_command(command: list[str], *, bootstrap: Path) -> list[str]:
    python_command = [
        sys.executable,
        "-I",
        str(bootstrap),
        *command[1:],
    ]
    sandbox_exec = shutil.which("sandbox-exec")
    if sandbox_exec:
        return [
            sandbox_exec,
            "-p",
            "(version 1) (allow default) (deny network*)",
            *python_command,
        ]
    return python_command


def _summary(value: str, limit: int = 2_000) -> str:
    normalized = value or ""
    return normalized[-limit:]


def _directory_size(path: Path) -> int:
    size = 0
    for item in path.rglob("*"):
        try:
            if item.is_file():
                size += item.stat().st_size
        except OSError:
            continue
    return size


def _artifact_payload(ref: ArtifactRef) -> dict[str, Any]:
    return {
        "content_sha256": ref.content_sha256,
        "location": ref.location,
        "producer_run_id": ref.producer_run_id,
        "media_type": ref.media_type,
        "size_bytes": ref.size_bytes,
    }


def _artifact_from(payload: dict[str, Any]) -> ArtifactRef:
    return ArtifactRef(**payload)


def _receipt_payload(receipt: RunnerReceipt) -> dict[str, Any]:
    return {
        "receipt_id": receipt.receipt_id,
        "route": receipt.route,
        "runner_name": receipt.runner_name,
        "physical_execution_id": receipt.physical_execution_id,
        "git_commit": receipt.git_commit,
        "dependency_lock_sha256": receipt.dependency_lock_sha256,
        "platform_context": list(receipt.platform_context),
        "hardware_context": list(receipt.hardware_context),
        "baseline_command": list(receipt.baseline_command),
        "candidate_command": list(receipt.candidate_command),
        "validation_command": list(receipt.validation_command),
        "environment_allowlist": list(receipt.environment_allowlist),
        "inherited_secret_names": list(receipt.inherited_secret_names),
        "enforced_limits": list(receipt.enforced_limits),
        "network_disabled": receipt.network_disabled,
        "adapter_name": receipt.adapter_name,
        "provider": receipt.provider,
    }


def _receipt_from(payload: dict[str, Any]) -> RunnerReceipt:
    return RunnerReceipt(
        receipt_id=payload["receipt_id"],
        route=payload["route"],
        runner_name=payload["runner_name"],
        physical_execution_id=payload["physical_execution_id"],
        git_commit=payload["git_commit"],
        dependency_lock_sha256=payload["dependency_lock_sha256"],
        platform_context=tuple(tuple(item) for item in payload["platform_context"]),
        hardware_context=tuple(tuple(item) for item in payload["hardware_context"]),
        baseline_command=tuple(payload["baseline_command"]),
        candidate_command=tuple(payload["candidate_command"]),
        validation_command=tuple(payload["validation_command"]),
        environment_allowlist=tuple(payload["environment_allowlist"]),
        inherited_secret_names=tuple(payload["inherited_secret_names"]),
        enforced_limits=tuple(tuple(item) for item in payload["enforced_limits"]),
        network_disabled=bool(payload["network_disabled"]),
        adapter_name=payload.get("adapter_name"),
        provider=payload.get("provider"),
    )


def _observation_payload(observation: MetricObservation) -> dict[str, Any]:
    return {
        "observation_id": observation.observation_id,
        "metric_name": observation.metric_name,
        "variant": observation.variant,
        "raw_samples": list(observation.raw_samples),
        "workload_ids": list(observation.workload_ids),
        "warmup_runs": observation.warmup_runs,
        "repeat_count": observation.repeat_count,
        "aggregation": observation.aggregation,
        "statistic": observation.statistic,
        "variance": observation.variance,
        "uncertainty_method": observation.uncertainty_method,
        "confidence_level": observation.confidence_level,
        "uncertainty_interval": (
            list(observation.uncertainty_interval)
            if observation.uncertainty_interval is not None
            else None
        ),
        "hardware_context": list(observation.hardware_context),
        "software_context": list(observation.software_context),
        "provenance_artifact_sha256": observation.provenance_artifact_sha256,
    }


def _observation_from(payload: dict[str, Any]) -> MetricObservation:
    interval = payload.get("uncertainty_interval")
    return MetricObservation(
        observation_id=payload["observation_id"],
        metric_name=payload["metric_name"],
        variant=payload["variant"],
        raw_samples=tuple(payload["raw_samples"]),
        workload_ids=tuple(payload["workload_ids"]),
        warmup_runs=int(payload["warmup_runs"]),
        repeat_count=int(payload["repeat_count"]),
        aggregation=payload["aggregation"],
        statistic=float(payload["statistic"]),
        variance=float(payload["variance"]),
        uncertainty_method=payload["uncertainty_method"],
        confidence_level=float(payload["confidence_level"]),
        uncertainty_interval=tuple(interval) if interval is not None else None,
        hardware_context=tuple(tuple(item) for item in payload["hardware_context"]),
        software_context=tuple(tuple(item) for item in payload["software_context"]),
        provenance_artifact_sha256=payload["provenance_artifact_sha256"],
    )


def _failure_payload(failure: ExperimentFailure | None) -> dict[str, Any] | None:
    if failure is None:
        return None
    return {
        "kind": failure.kind,
        "message": failure.message,
        "variant": failure.variant,
        "exit_status": failure.exit_status,
        "details": list(failure.details),
    }


def _failure_from(payload: dict[str, Any] | None) -> ExperimentFailure | None:
    if payload is None:
        return None
    return ExperimentFailure(
        kind=payload["kind"],
        message=payload["message"],
        variant=payload.get("variant"),
        exit_status=payload.get("exit_status"),
        details=tuple(tuple(item) for item in payload.get("details", [])),
    )


def _run_payload(run: ExperimentRun) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "blueprint_sha256": run.blueprint.blueprint_sha256,
        "run_id": run.run_id,
        "execution_manifest_sha256": run.execution_manifest_sha256,
        "runner_receipt": _receipt_payload(run.runner_receipt),
        "baseline_ref": _artifact_payload(run.baseline_ref),
        "candidate_ref": _artifact_payload(run.candidate_ref),
        "stdout_summary": run.stdout_summary,
        "stderr_summary": run.stderr_summary,
        "artifacts": [_artifact_payload(item) for item in run.artifacts],
        "observations": [_observation_payload(item) for item in run.observations],
        "status": run.status,
        "failure": _failure_payload(run.failure),
        "baseline_exit_status": run.baseline_exit_status,
        "candidate_exit_status": run.candidate_exit_status,
        "started_at": run.started_at,
        "finished_at": run.finished_at,
        "measurement_complete": run.measurement_complete,
    }


def _run_from(payload: dict[str, Any], blueprint: ExperimentBlueprint) -> ExperimentRun:
    if payload.get("blueprint_sha256") != blueprint.blueprint_sha256:
        raise ValueError("run id is already bound to a different experiment blueprint")
    return ExperimentRun(
        run_id=payload["run_id"],
        blueprint=blueprint,
        execution_manifest_sha256=payload["execution_manifest_sha256"],
        runner_receipt=_receipt_from(payload["runner_receipt"]),
        baseline_ref=_artifact_from(payload["baseline_ref"]),
        candidate_ref=_artifact_from(payload["candidate_ref"]),
        stdout_summary=payload["stdout_summary"],
        stderr_summary=payload["stderr_summary"],
        artifacts=tuple(_artifact_from(item) for item in payload["artifacts"]),
        observations=tuple(_observation_from(item) for item in payload["observations"]),
        status=payload["status"],
        failure=_failure_from(payload.get("failure")),
        baseline_exit_status=payload.get("baseline_exit_status"),
        candidate_exit_status=payload.get("candidate_exit_status"),
        started_at=payload["started_at"],
        finished_at=payload["finished_at"],
        measurement_complete=bool(payload["measurement_complete"]),
    )


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    temporary.replace(path)


@dataclass(frozen=True)
class VariantExecution:
    variant: str
    command: tuple[str, ...]
    exit_status: int
    timed_out: bool
    memory_exceeded: bool
    disk_exceeded: bool
    stdout_path: Path
    stderr_path: Path
    metrics_path: Path
    sandbox_violations_path: Path
    stdout: str
    stderr: str


class ExperimentRunner(Protocol):
    def missing_capabilities(self, blueprint: ExperimentBlueprint) -> tuple[str, ...]: ...

    def run(self, blueprint: ExperimentBlueprint, *, run_id: str) -> ExperimentRun: ...


class LocalCapabilityError(RuntimeError):
    def __init__(self, missing_capabilities: tuple[str, ...]) -> None:
        self.missing_capabilities = missing_capabilities
        super().__init__(
            "local runner is missing capabilities: " + ", ".join(missing_capabilities)
        )


class LocalExperimentRunner:
    def __init__(
        self,
        *,
        artifact_root: Path,
        repository_root: Path,
        maximum_local_wall_time_seconds: int = 60,
    ) -> None:
        self.artifact_root = Path(artifact_root)
        self.repository_root = Path(repository_root)
        self.maximum_local_wall_time_seconds = int(maximum_local_wall_time_seconds)

    def missing_capabilities(self, blueprint: ExperimentBlueprint) -> tuple[str, ...]:
        missing: list[str] = []
        if _git_commit(self.repository_root) is None:
            missing.append("immutable_code_identity")
        if blueprint.budget.gpu_count:
            missing.append("gpu")
        if blueprint.budget.max_cost_usd > 0:
            missing.append("paid_compute")
        if blueprint.budget.network_allowed:
            missing.append("network")
        if blueprint.dataset.privacy_class in {"private", "restricted"}:
            missing.append("private_data_egress")
        if blueprint.budget.wall_time_seconds > self.maximum_local_wall_time_seconds:
            missing.append("long_running")
        if "browser" in blueprint.safety_approval_class.lower():
            missing.append("browser_login")
        return tuple(dict.fromkeys(missing))

    def _verify_inputs(self, blueprint: ExperimentBlueprint) -> None:
        refs = [
            *(item.artifact for item in blueprint.dataset.inputs),
            blueprint.environment.dependency_lock,
            blueprint.baseline.artifact,
            blueprint.candidate.artifact,
        ]
        invalid = [ref.location for ref in refs if not ref.verify_local()]
        if invalid:
            raise ValueError("immutable input artifact hash mismatch: " + ", ".join(invalid))

    def _prepare_dataset(self, blueprint: ExperimentBlueprint, attempt_dir: Path) -> Path:
        dataset_dir = attempt_dir / "dataset"
        dataset_dir.mkdir(parents=True, exist_ok=True)
        for item in blueprint.dataset.inputs:
            target = dataset_dir / item.logical_name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item.artifact.location, target)
            target.chmod(0o444)
        return dataset_dir

    def _dataset_integrity(
        self,
        blueprint: ExperimentBlueprint,
        dataset_dir: Path,
    ) -> bool:
        for item in blueprint.dataset.inputs:
            path = dataset_dir / item.logical_name
            if not path.is_file():
                return False
            content = path.read_bytes()
            if (
                len(content) != item.artifact.size_bytes
                or hashlib.sha256(content).hexdigest() != item.artifact.content_sha256
            ):
                return False
        return True

    def _safe_environment(
        self,
        blueprint: ExperimentBlueprint,
        *,
        temp_dir: Path,
    ) -> dict[str, str]:
        environment = {
            "GETINFO_EXPERIMENT_SANDBOX": "1",
            "LANG": "C.UTF-8",
            "LC_ALL": "C.UTF-8",
            "OMP_NUM_THREADS": str(blueprint.budget.cpu_cores),
            "OPENBLAS_NUM_THREADS": str(blueprint.budget.cpu_cores),
            "PYTHONHASHSEED": "0",
            "PYTHONNOUSERSITE": "1",
            "TEMP": str(temp_dir),
            "TMP": str(temp_dir),
            "TMPDIR": str(temp_dir),
        }
        for key, value in blueprint.environment.environment_variables:
            if key not in _SAFE_ENVIRONMENT_NAMES:
                raise ValueError(f"environment variable is not allowlisted: {key}")
            environment[key] = value
        return environment

    def _expanded_command(
        self,
        *,
        blueprint: ExperimentBlueprint,
        variant_name: str,
        condition_dir: Path,
        dataset_dir: Path,
    ) -> tuple[list[str], Path, Path]:
        manifest = blueprint.baseline if variant_name == "baseline" else blueprint.candidate
        source_suffix = Path(manifest.artifact.location).suffix or ".py"
        source_path = condition_dir / f"source{source_suffix}"
        shutil.copy2(manifest.artifact.location, source_path)
        if hashlib.sha256(source_path.read_bytes()).hexdigest() != manifest.artifact.content_sha256:
            raise ValueError(f"{variant_name} source changed while entering the sandbox")
        source_path.chmod(0o444)
        metrics_path = condition_dir / manifest.metrics_filename
        metrics_path.unlink(missing_ok=True)
        replacements = {
            "{source}": str(source_path),
            "{dataset_dir}": str(dataset_dir),
            "{metrics_path}": str(metrics_path),
        }
        command: list[str] = []
        for argument in manifest.command:
            expanded = argument
            for placeholder, value in replacements.items():
                expanded = expanded.replace(placeholder, value)
            command.append(expanded)
        if not command or command[0] not in _PYTHON_COMMANDS:
            raise ValueError("local runner only allows declared Python commands")
        return command, source_path, metrics_path

    def _execute_variant(
        self,
        *,
        blueprint: ExperimentBlueprint,
        variant_name: str,
        attempt_dir: Path,
        dataset_dir: Path,
        timeout_seconds: float,
    ) -> VariantExecution:
        condition_dir = attempt_dir / variant_name
        condition_dir.mkdir(parents=True, exist_ok=True)
        temp_dir = condition_dir / "tmp"
        temp_dir.mkdir(parents=True, exist_ok=True)
        sandbox_violations_path = condition_dir / "sandbox-violations.json"
        bootstrap = condition_dir / "_getinfo_sandbox.py"
        bootstrap.write_text(
            _bootstrap_source(
                read_roots=(
                    condition_dir,
                    dataset_dir,
                    *_runtime_read_roots(),
                ),
                write_roots=(condition_dir,),
                violation_path=sandbox_violations_path,
            ),
            encoding="utf-8",
        )
        command, _, metrics_path = self._expanded_command(
            blueprint=blueprint,
            variant_name=variant_name,
            condition_dir=condition_dir,
            dataset_dir=dataset_dir,
        )
        started = time.monotonic()
        timed_out = False
        memory_exceeded = False
        disk_exceeded = False
        process = subprocess.Popen(
            _sandbox_command(command, bootstrap=bootstrap),
            cwd=condition_dir,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=self._safe_environment(blueprint, temp_dir=temp_dir),
            preexec_fn=_preexec_limits(blueprint),
            start_new_session=True,
        )
        deadline = started + max(0.1, timeout_seconds)
        memory_limit_kb = blueprint.budget.memory_mb * 1024
        disk_limit_bytes = blueprint.budget.disk_mb * 1024 * 1024
        while process.poll() is None:
            if time.monotonic() >= deadline:
                timed_out = True
                _terminate_process_group(process)
                break
            if _resident_process_tree_memory_kb(process.pid) > memory_limit_kb:
                memory_exceeded = True
                _terminate_process_group(process)
                break
            if _directory_size(condition_dir) > disk_limit_bytes:
                disk_exceeded = True
                _terminate_process_group(process)
                break
            time.sleep(0.02)
        stdout, stderr = process.communicate()
        disk_exceeded = (
            disk_exceeded
            or _directory_size(condition_dir) > disk_limit_bytes
        )
        if timed_out:
            exit_status = 124
        elif memory_exceeded:
            exit_status = 137
        elif disk_exceeded:
            exit_status = 153
        else:
            exit_status = int(process.returncode)
        stdout_path = condition_dir / "stdout.txt"
        stderr_path = condition_dir / "stderr.txt"
        stdout_path.write_text(stdout, encoding="utf-8")
        stderr_path.write_text(stderr, encoding="utf-8")
        elapsed = time.monotonic() - started
        (condition_dir / "process.json").write_text(
            json.dumps(
                {
                    "command": command,
                    "elapsed_seconds": elapsed,
                    "exit_status": exit_status,
                    "memory_exceeded": memory_exceeded,
                    "disk_exceeded": disk_exceeded,
                    "sandbox_violation_count": len(
                        self._sandbox_violations(sandbox_violations_path)
                    ),
                    "timed_out": timed_out,
                },
                sort_keys=True,
            ),
            encoding="utf-8",
        )
        return VariantExecution(
            variant=variant_name,
            command=tuple(command),
            exit_status=exit_status,
            timed_out=timed_out,
            memory_exceeded=memory_exceeded,
            disk_exceeded=disk_exceeded,
            stdout_path=stdout_path,
            stderr_path=stderr_path,
            metrics_path=metrics_path,
            sandbox_violations_path=sandbox_violations_path,
            stdout=stdout,
            stderr=stderr,
        )

    @staticmethod
    def _sandbox_violations(path: Path) -> tuple[dict[str, Any], ...]:
        if not path.is_file():
            return ()
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return ({"event": "sandbox_receipt_invalid", "detail": str(path)},)
        if not isinstance(payload, list):
            return ({"event": "sandbox_receipt_invalid", "detail": str(path)},)
        return tuple(item for item in payload if isinstance(item, dict))

    def _failure_for_execution(
        self,
        execution: VariantExecution,
    ) -> ExperimentFailure | None:
        violations = self._sandbox_violations(execution.sandbox_violations_path)
        if violations:
            return ExperimentFailure(
                kind="sandbox_violation",
                message=f"{execution.variant} attempted an operation outside its declared sandbox",
                variant=execution.variant,
                exit_status=execution.exit_status,
                details=tuple(
                    (
                        str(item.get("event") or "unknown"),
                        str(item.get("detail") or "")[:300],
                    )
                    for item in violations[:8]
                ),
            )
        if execution.timed_out:
            return ExperimentFailure(
                kind="timeout",
                message=f"{execution.variant} exceeded the declared wall-time budget",
                variant=execution.variant,
                exit_status=execution.exit_status,
            )
        if execution.memory_exceeded:
            return ExperimentFailure(
                kind="oom",
                message=f"{execution.variant} exhausted its memory budget",
                variant=execution.variant,
                exit_status=execution.exit_status,
            )
        if execution.disk_exceeded:
            return ExperimentFailure(
                kind="disk_limit",
                message=f"{execution.variant} exhausted its aggregate disk budget",
                variant=execution.variant,
                exit_status=execution.exit_status,
            )
        if execution.exit_status != 0:
            lowered = execution.stderr.lower()
            missing_dependency = (
                "modulenotfounderror" in lowered
                or "no module named" in lowered
                or "importerror" in lowered
            )
            oom = (
                "memoryerror" in lowered
                or "cannot allocate memory" in lowered
                or execution.exit_status in {-9, 137}
            )
            return ExperimentFailure(
                kind=(
                    "oom"
                    if oom
                    else "missing_dependency"
                    if missing_dependency
                    else "nonzero_exit"
                ),
                message=(
                    f"{execution.variant} exhausted its memory budget"
                    if oom
                    else f"{execution.variant} is missing a declared dependency"
                    if missing_dependency
                    else f"{execution.variant} exited with status {execution.exit_status}"
                ),
                variant=execution.variant,
                exit_status=execution.exit_status,
            )
        return None

    def _parse_observations(
        self,
        *,
        blueprint: ExperimentBlueprint,
        execution: VariantExecution,
        provenance_artifact_sha256: str,
        hardware_context: tuple[tuple[str, str], ...],
        software_context: tuple[tuple[str, str], ...],
    ) -> tuple[tuple[MetricObservation, ...], ExperimentFailure | None]:
        if not execution.metrics_path.is_file():
            return (), ExperimentFailure(
                kind="missing_metric",
                message=f"{execution.variant} did not produce the declared metrics artifact",
                variant=execution.variant,
                exit_status=execution.exit_status,
            )
        try:
            payload = json.loads(execution.metrics_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return (), ExperimentFailure(
                kind="missing_metric",
                message=f"{execution.variant} metrics artifact is not valid JSON",
                variant=execution.variant,
                exit_status=execution.exit_status,
            )
        if not isinstance(payload, dict):
            return (), ExperimentFailure(
                kind="missing_metric",
                message=f"{execution.variant} metrics artifact must be an object",
                variant=execution.variant,
                exit_status=execution.exit_status,
            )
        observations: list[MetricObservation] = []
        for spec in blueprint.metrics:
            raw = payload.get(spec.name)
            if not isinstance(raw, dict) or not isinstance(raw.get("samples"), list):
                return tuple(observations), ExperimentFailure(
                    kind="missing_metric",
                    message=f"{execution.variant} is missing raw samples for {spec.name}",
                    variant=execution.variant,
                    exit_status=execution.exit_status,
                )
            samples = tuple(raw["samples"])
            workload_ids = tuple(raw.get("workload_ids") or ())
            if (
                len(samples) < spec.minimum_samples
                or workload_ids != blueprint.dataset.workload_ids
                or len(samples) != len(workload_ids)
            ):
                return tuple(observations), ExperimentFailure(
                    kind="partial_workload",
                    message=(
                        f"{execution.variant} did not measure the complete immutable workload "
                        f"for {spec.name}"
                    ),
                    variant=execution.variant,
                    exit_status=execution.exit_status,
                    details=(
                        ("expected_workloads", str(len(blueprint.dataset.workload_ids))),
                        ("observed_workloads", str(len(workload_ids))),
                    ),
                )
            warmup_runs = int(raw.get("warmup_runs") or 0)
            repeat_count = int(raw.get("repeat_count") or 0)
            timing_metric = spec.unit.lower() in {
                "s",
                "sec",
                "second",
                "seconds",
                "ms",
                "millisecond",
                "milliseconds",
            }
            if timing_metric and (warmup_runs < 1 or repeat_count < 2):
                return tuple(observations), ExperimentFailure(
                    kind="insufficient_repetitions",
                    message=f"{execution.variant} timing metric lacks warmup/repeat evidence",
                    variant=execution.variant,
                    exit_status=execution.exit_status,
                )
            observations.append(
                MetricObservation.from_samples(
                    observation_id=(
                        f"observation-{execution.variant}-{spec.name}-"
                        + hashlib.sha256(
                            (
                                execution.variant
                                + spec.name
                                + provenance_artifact_sha256
                            ).encode()
                        ).hexdigest()[:16]
                    ),
                    metric_name=spec.name,
                    variant=execution.variant,
                    raw_samples=samples,
                    workload_ids=workload_ids,
                    warmup_runs=warmup_runs,
                    repeat_count=max(1, repeat_count),
                    aggregation=spec.aggregation,
                    uncertainty_method=spec.uncertainty_method,
                    confidence_level=spec.confidence_level,
                    hardware_context=hardware_context,
                    software_context=software_context,
                    provenance_artifact_sha256=provenance_artifact_sha256,
                )
            )
        return tuple(observations), None

    def run(self, blueprint: ExperimentBlueprint, *, run_id: str) -> ExperimentRun:
        missing = self.missing_capabilities(blueprint)
        if missing:
            raise LocalCapabilityError(missing)
        normalized_run_id = _safe_id(run_id, "run_id")
        self._verify_inputs(blueprint)
        run_dir = self.artifact_root / normalized_run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        cache_path = run_dir / "run.json"
        with FileLock(str(run_dir / ".execution.lock")):
            if cache_path.is_file():
                cached = json.loads(cache_path.read_text(encoding="utf-8"))
                return _run_from(cached, blueprint)
            attempt_dir = run_dir / "attempt-1"
            attempt_dir.mkdir(parents=True, exist_ok=True)
            physical_execution_id = (
                "physical-"
                + hashlib.sha256(
                    (normalized_run_id + blueprint.blueprint_sha256).encode()
                ).hexdigest()[:24]
            )
            started_at = _utc_now()
            _write_json_atomic(
                run_dir / "execution-state.json",
                {
                    "status": "running",
                    "physical_execution_id": physical_execution_id,
                    "blueprint_sha256": blueprint.blueprint_sha256,
                    "started_at": started_at,
                },
            )
            dataset_dir = self._prepare_dataset(blueprint, attempt_dir)
            platform_context = _platform_context()
            hardware_context = _hardware_context()
            software_context = (
                ("dependency_lock_sha256", blueprint.environment.dependency_lock.content_sha256),
                ("git_commit", blueprint.environment.git_commit),
                ("runtime", blueprint.environment.runtime),
            )
            deadline = time.monotonic() + blueprint.budget.wall_time_seconds
            baseline_execution = self._execute_variant(
                blueprint=blueprint,
                variant_name="baseline",
                attempt_dir=attempt_dir,
                dataset_dir=dataset_dir,
                timeout_seconds=max(0.1, deadline - time.monotonic()),
            )
            executions = [baseline_execution]
            observations: list[MetricObservation] = []
            failure = self._failure_for_execution(baseline_execution)
            if failure is None and not self._dataset_integrity(blueprint, dataset_dir):
                failure = ExperimentFailure(
                    kind="altered_dataset",
                    message="baseline altered the immutable workload before candidate execution",
                    variant="baseline",
                    exit_status=baseline_execution.exit_status,
                )
            if failure is None:
                baseline_observations, failure = self._parse_observations(
                    blueprint=blueprint,
                    execution=baseline_execution,
                    provenance_artifact_sha256=blueprint.baseline.artifact.content_sha256,
                    hardware_context=hardware_context,
                    software_context=software_context,
                )
                observations.extend(baseline_observations)
            candidate_execution: VariantExecution | None = None
            if failure is None:
                candidate_execution = self._execute_variant(
                    blueprint=blueprint,
                    variant_name="candidate",
                    attempt_dir=attempt_dir,
                    dataset_dir=dataset_dir,
                    timeout_seconds=max(0.1, deadline - time.monotonic()),
                )
                executions.append(candidate_execution)
                failure = self._failure_for_execution(candidate_execution)
                if failure is None and not self._dataset_integrity(blueprint, dataset_dir):
                    failure = ExperimentFailure(
                        kind="altered_dataset",
                        message="candidate altered the immutable workload during measurement",
                        variant="candidate",
                        exit_status=candidate_execution.exit_status,
                    )
                if failure is None:
                    candidate_observations, failure = self._parse_observations(
                        blueprint=blueprint,
                        execution=candidate_execution,
                        provenance_artifact_sha256=blueprint.candidate.artifact.content_sha256,
                        hardware_context=hardware_context,
                        software_context=software_context,
                    )
                    observations.extend(candidate_observations)
            if failure is None and blueprint.validation_command != _BUILTIN_VALIDATION_COMMAND:
                failure = ExperimentFailure(
                    kind="validation_failed",
                    message="deterministic validation command is unsupported",
                    variant="validation",
                )
            disk_limit_bytes = blueprint.budget.disk_mb * 1024 * 1024
            if failure is None and _directory_size(attempt_dir) > disk_limit_bytes:
                failure = ExperimentFailure(
                    kind="disk_limit",
                    message="experiment artifacts exceeded the declared disk budget",
                    variant="validation",
                )
            status = (
                "partial"
                if failure is not None
                and failure.kind in {"partial_workload", "insufficient_repetitions"}
                else "failed"
                if failure is not None
                else "measured"
            )
            artifacts: list[ArtifactRef] = []
            for execution in executions:
                artifacts.extend(
                    (
                        _artifact(
                            execution.stdout_path,
                            producer_run_id=normalized_run_id,
                            media_type="text/plain",
                        ),
                        _artifact(
                            execution.stderr_path,
                            producer_run_id=normalized_run_id,
                            media_type="text/plain",
                        ),
                    )
                )
                if execution.metrics_path.is_file():
                    artifacts.append(
                        _artifact(
                            execution.metrics_path,
                            producer_run_id=normalized_run_id,
                            media_type="application/json",
                        )
                    )
                if self._sandbox_violations(execution.sandbox_violations_path):
                    artifacts.append(
                        _artifact(
                            execution.sandbox_violations_path,
                            producer_run_id=normalized_run_id,
                            media_type="application/vnd.getinfo.sandbox-violations+json",
                        )
                    )
            baseline_command = baseline_execution.command
            candidate_command = (
                candidate_execution.command
                if candidate_execution is not None
                else blueprint.candidate.command
            )
            actual_git_commit = _git_commit(self.repository_root)
            if actual_git_commit is None:
                raise LocalCapabilityError(("immutable_code_identity",))
            receipt = RunnerReceipt(
                receipt_id=(
                    "runner-receipt-"
                    + str(uuid.uuid5(uuid.NAMESPACE_URL, physical_execution_id))
                ),
                route="local",
                runner_name="getinfo-local-sandbox-v1",
                physical_execution_id=physical_execution_id,
                git_commit=actual_git_commit,
                dependency_lock_sha256=blueprint.environment.dependency_lock.content_sha256,
                platform_context=platform_context,
                hardware_context=hardware_context,
                baseline_command=tuple(baseline_command),
                candidate_command=tuple(candidate_command),
                validation_command=blueprint.validation_command,
                environment_allowlist=tuple(sorted(self._safe_environment(
                    blueprint,
                    temp_dir=attempt_dir / "receipt-temp",
                ))),
                inherited_secret_names=(),
                enforced_limits=(
                    ("cpu_cores", str(blueprint.budget.cpu_cores)),
                    (
                        "containment_backend",
                        "python_audit_v1+macos_sandbox_exec"
                        if shutil.which("sandbox-exec")
                        else "python_audit_v1",
                    ),
                    ("disk_mb", str(blueprint.budget.disk_mb)),
                    ("max_processes", str(blueprint.budget.max_processes)),
                    ("memory_mb", str(blueprint.budget.memory_mb)),
                    ("wall_time_seconds", str(blueprint.budget.wall_time_seconds)),
                ),
                network_disabled=True,
            )
            execution_manifest_sha256 = canonical_sha256(
                {
                    "blueprint_sha256": blueprint.blueprint_sha256,
                    "physical_execution_id": physical_execution_id,
                    "dataset_manifest_sha256": blueprint.dataset.manifest_sha256,
                    "environment_manifest_sha256": blueprint.environment.manifest_sha256,
                    "baseline_artifact_sha256": blueprint.baseline.artifact.content_sha256,
                    "candidate_artifact_sha256": blueprint.candidate.artifact.content_sha256,
                    "baseline_command": list(baseline_command),
                    "candidate_command": list(candidate_command),
                    "validation_command": list(blueprint.validation_command),
                    "limits": list(receipt.enforced_limits),
                    "network_disabled": receipt.network_disabled,
                }
            )
            finished_at = _utc_now()
            run = ExperimentRun(
                run_id=normalized_run_id,
                blueprint=blueprint,
                execution_manifest_sha256=execution_manifest_sha256,
                runner_receipt=receipt,
                baseline_ref=blueprint.baseline.artifact,
                candidate_ref=blueprint.candidate.artifact,
                stdout_summary="\n".join(_summary(item.stdout) for item in executions),
                stderr_summary="\n".join(_summary(item.stderr) for item in executions),
                artifacts=tuple(artifacts),
                observations=tuple(observations),
                status=status,
                failure=failure,
                baseline_exit_status=baseline_execution.exit_status,
                candidate_exit_status=(
                    candidate_execution.exit_status if candidate_execution is not None else -1
                ),
                started_at=started_at,
                finished_at=finished_at,
                measurement_complete=failure is None,
            )
            _write_json_atomic(cache_path, _run_payload(run))
            _write_json_atomic(
                run_dir / "execution-state.json",
                {
                    "status": status,
                    "physical_execution_id": physical_execution_id,
                    "blueprint_sha256": blueprint.blueprint_sha256,
                    "started_at": started_at,
                    "finished_at": finished_at,
                    "run_receipt_sha256": hashlib.sha256(cache_path.read_bytes()).hexdigest(),
                },
            )
            return run
