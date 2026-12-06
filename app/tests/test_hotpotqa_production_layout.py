from __future__ import annotations

import hashlib
import json
import os
import stat
from pathlib import Path

import pytest

import getinfo.experiments.hotpotqa_production_layout as layout_module
from getinfo.experiments.hotpotqa_authority import HotpotQAAuthority
from getinfo.experiments.hotpotqa_production_layout import (
    HotpotQAProductionLayoutBlocked,
    HotpotQAProductionSourceBundle,
    load_hotpotqa_production_layout,
    stage_hotpotqa_production_layout,
    transfer_hotpotqa_prediction_for_evaluation,
)


def _sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _source_bundle(tmp_path: Path) -> HotpotQAProductionSourceBundle:
    root = tmp_path / "source"
    request_path = root / "experiment" / "request.json"
    lock_path = root / "experiment" / "environment" / "requirements-production.lock"
    manifest_path = root / "benchmark" / "manifest.json"
    tasks_path = root / "benchmark" / "tasks.jsonl"
    gold_path = root / "benchmark" / "gold.jsonl"
    request_path.parent.mkdir(parents=True)
    lock_path.parent.mkdir(parents=True)
    manifest_path.parent.mkdir(parents=True)
    request_path.write_text('{"request":"frozen"}\n', encoding="utf-8")
    lock_path.write_text("package==1.0 --hash=sha256:" + "a" * 64 + "\n", encoding="utf-8")
    manifest_path.write_text('{"benchmark":"HotpotQA"}\n', encoding="utf-8")
    tasks_path.write_text('{"id":"task-1","question":"q"}\n', encoding="utf-8")
    gold_path.write_text('{"id":"task-1","answer":"a"}\n', encoding="utf-8")
    return HotpotQAProductionSourceBundle(
        root=root,
        request_path=request_path,
        dependency_lock_path=lock_path,
        benchmark_manifest_path=manifest_path,
        tasks_path=tasks_path,
        gold_path=gold_path,
        request_id="hotpotqa-request-" + "1" * 24,
        request_sha256="1" * 64,
        benchmark_manifest_sha256=_sha256(manifest_path.read_bytes()),
        tasks_sha256=_sha256(tasks_path.read_bytes()),
        gold_sha256=_sha256(gold_path.read_bytes()),
    )


def _stage(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    source = _source_bundle(tmp_path)
    monkeypatch.setattr(layout_module.os, "geteuid", lambda: 0)
    monkeypatch.setattr(layout_module.os, "chown", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        layout_module,
        "validate_hotpotqa_production_source_bundle",
        lambda _root: source,
    )
    layout = stage_hotpotqa_production_layout(
        source_root=source.root,
        run_root=tmp_path / "run",
        prediction_uid=2101,
        prediction_gid=2101,
        evaluation_uid=2102,
        evaluation_gid=2102,
    )
    return source, layout


def test_stage_separates_public_inputs_and_private_gold(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source, layout = _stage(tmp_path, monkeypatch)

    for phase_root in (layout.prediction_root, layout.evaluation_root):
        assert (phase_root / "benchmark" / "manifest.json").read_bytes() == (
            source.benchmark_manifest_path.read_bytes()
        )
        assert (phase_root / "benchmark" / "tasks.jsonl").read_bytes() == (
            source.tasks_path.read_bytes()
        )
        assert (phase_root / "experiment" / "request.json").read_bytes() == (
            source.request_path.read_bytes()
        )
        assert (
            phase_root / "experiment" / "environment" / "requirements-production.lock"
        ).read_bytes() == source.dependency_lock_path.read_bytes()
        assert not (phase_root / "benchmark" / "gold.jsonl").exists()
        assert stat.S_IMODE(phase_root.stat().st_mode) == 0o700

    assert layout.private_gold_path.read_bytes() == source.gold_path.read_bytes()
    assert stat.S_IMODE(layout.private_gold_path.stat().st_mode) == 0o440
    assert stat.S_IMODE(layout.layout_receipt_path.stat().st_mode) == 0o600
    receipt = json.loads(layout.layout_receipt_path.read_text(encoding="utf-8"))
    assert receipt["request_id"] == source.request_id
    assert receipt["gold_sha256"] == source.gold_sha256
    assert receipt["worker_gold_paths"] == []

    prediction_paths = layout.prediction_isolation_paths()
    assert prediction_paths.evaluator_gold_path == layout.private_gold_path
    assert set(prediction_paths.prediction_inputs) == set(layout.prediction_inputs)
    assert set(prediction_paths.evaluation_inputs) == set(layout.evaluation_inputs)

    loaded = load_hotpotqa_production_layout(layout.run_root)
    assert loaded == layout


def test_load_layout_rejects_public_input_tampering(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _source, layout = _stage(tmp_path, monkeypatch)
    tasks_path = layout.prediction_root / "benchmark" / "tasks.jsonl"
    tasks_path.chmod(0o640)
    tasks_path.write_text(
        '{"id":"tampered"}\n',
        encoding="utf-8",
    )

    with pytest.raises(
        HotpotQAProductionLayoutBlocked,
        match="public input hash",
    ):
        load_hotpotqa_production_layout(layout.run_root)


def test_stage_rejects_a_symlinked_source_artifact(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = _source_bundle(tmp_path)
    real_tasks = source.tasks_path.with_name("real-tasks.jsonl")
    source.tasks_path.replace(real_tasks)
    source.tasks_path.symlink_to(real_tasks)
    monkeypatch.setattr(layout_module.os, "geteuid", lambda: 0)
    monkeypatch.setattr(layout_module.os, "chown", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        layout_module,
        "validate_hotpotqa_production_source_bundle",
        lambda _root: source,
    )

    with pytest.raises(
        HotpotQAProductionLayoutBlocked,
        match="symlink",
    ):
        stage_hotpotqa_production_layout(
            source_root=source.root,
            run_root=tmp_path / "run",
            prediction_uid=2101,
            prediction_gid=2101,
            evaluation_uid=2102,
            evaluation_gid=2102,
        )


def _complete_prediction_authority(
    *,
    layout,
    tmp_path: Path,
    request_id: str,
    request_sha256: str,
    job_bundle_sha256: str,
) -> HotpotQAAuthority:
    authority = HotpotQAAuthority(
        key=b"production-layout-authority-key-32-bytes-minimum",
        trust_class="production_root",
        ledger_path=tmp_path / "host-authority" / "ledger.sqlite",
        receipt_root=tmp_path / "host-authority" / "receipts",
    )
    execution = layout.prediction_root / "execution"
    execution.mkdir()
    direct = b'{"task_id":"task-1","answer":"a"}\n'
    react = b'{"task_id":"task-1","answer":"a"}\n'
    (execution / "direct.jsonl").write_bytes(direct)
    (execution / "react.jsonl").write_bytes(react)
    manifest = (
        json.dumps(
            {
                "artifacts": {
                    "direct": {"sha256": _sha256(direct)},
                    "react": {"sha256": _sha256(react)},
                },
                "status": "completed",
            },
            sort_keys=True,
        )
        + "\n"
    ).encode("utf-8")
    (execution / "manifest.json").write_bytes(manifest)
    worker = (
        json.dumps(
            {
                "phase": "prediction_only",
                "status": "completed",
                "execution_sha256": _sha256(manifest),
            },
            sort_keys=True,
        )
        + "\n"
    ).encode("utf-8")
    (layout.prediction_root / "prediction-receipt.json").write_bytes(worker)
    claim = authority.claim_phase(
        request_id=request_id,
        request_sha256=request_sha256,
        job_bundle_sha256=job_bundle_sha256,
        phase="prediction_without_gold",
        bundle_root=layout.prediction_root,
    )
    authority.complete_phase(
        claim,
        worker_receipt_sha256=_sha256(worker),
        result_artifact_sha256=_sha256(manifest),
        provider_attestation_sha256="2" * 64,
        isolation_policy_sha256="3" * 64,
    )
    return authority


def test_transfer_rechecks_authority_and_copies_read_only_prediction(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source, layout = _stage(tmp_path, monkeypatch)
    external_request_sha256 = "4" * 64
    job_bundle_sha256 = "5" * 64
    authority = _complete_prediction_authority(
        layout=layout,
        tmp_path=tmp_path,
        request_id=source.request_id,
        request_sha256=external_request_sha256,
        job_bundle_sha256=job_bundle_sha256,
    )

    transfer = transfer_hotpotqa_prediction_for_evaluation(
        layout=layout,
        authority=authority,
        request_id=source.request_id,
        request_sha256=external_request_sha256,
        job_bundle_sha256=job_bundle_sha256,
        evaluation_uid=2102,
        evaluation_gid=2102,
    )

    assert transfer.execution_manifest_sha256 == _sha256(
        (layout.prediction_root / "execution" / "manifest.json").read_bytes()
    )
    assert (
        layout.evaluation_root / "execution" / "manifest.json"
    ).read_bytes() == (layout.prediction_root / "execution" / "manifest.json").read_bytes()
    assert stat.S_IMODE(
        (layout.evaluation_root / "execution" / "manifest.json").stat().st_mode
    ) == 0o440
    assert stat.S_IMODE(
        (layout.evaluation_root / "prediction-receipt.json").stat().st_mode
    ) == 0o440
    assert stat.S_IMODE(transfer.transfer_receipt_path.stat().st_mode) == 0o600
    evaluation_paths = layout.evaluation_isolation_paths()
    assert layout.evaluation_root / "execution" / "manifest.json" in (
        evaluation_paths.evaluation_inputs
    )

    with pytest.raises(
        HotpotQAProductionLayoutBlocked,
        match="already contains",
    ):
        transfer_hotpotqa_prediction_for_evaluation(
            layout=layout,
            authority=authority,
            request_id=source.request_id,
            request_sha256=external_request_sha256,
            job_bundle_sha256=job_bundle_sha256,
            evaluation_uid=2102,
            evaluation_gid=2102,
        )


def test_transfer_rejects_prediction_tampering_after_authority_completion(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source, layout = _stage(tmp_path, monkeypatch)
    request_sha256 = "4" * 64
    job_bundle_sha256 = "5" * 64
    authority = _complete_prediction_authority(
        layout=layout,
        tmp_path=tmp_path,
        request_id=source.request_id,
        request_sha256=request_sha256,
        job_bundle_sha256=job_bundle_sha256,
    )
    (layout.prediction_root / "execution" / "manifest.json").write_text(
        '{"status":"tampered"}\n',
        encoding="utf-8",
    )

    with pytest.raises(
        HotpotQAProductionLayoutBlocked,
        match="execution manifest hash",
    ):
        transfer_hotpotqa_prediction_for_evaluation(
            layout=layout,
            authority=authority,
            request_id=source.request_id,
            request_sha256=request_sha256,
            job_bundle_sha256=job_bundle_sha256,
            evaluation_uid=2102,
            evaluation_gid=2102,
        )
