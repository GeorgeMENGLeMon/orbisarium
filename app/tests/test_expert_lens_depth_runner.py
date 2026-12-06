from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from getinfo.intelligence import expert_lens_depth_runner as depth_runner
from getinfo.intelligence.expert_lens import load_expert_lens_profiles
from getinfo.intelligence.expert_lens_depth_loop import (
    _canonical_sha256,
    _depth_non_loop_evaluation_sha256,
    _depth_state_projection_sha256,
    _loop_closure_attestation_hmac,
)
from getinfo.intelligence.expert_lens_depth_runner import (
    _build_governed_context,
    _dynamic_provider_preflight,
    _governed_stage_id,
    _governance_wall_budget,
    _loop_evidence_identity_ids,
    _non_loop_average_score,
    _reanalyzed_new_evidence_ids,
    _select_governed_stage_attempt,
    _state_binding_hmac,
    _validated_improvement_result,
    run_ai_json_agent,
    run_expert_lens_depth_iteration,
    run_expert_lens_depth_loop,
    write_improvement_evidence_bundle,
)
from getinfo.harness.contracts import Observation


TASK11_KEY = b"task-11-test-integrity-key-32-bytes!!"


def _attested_iteration_state() -> dict[str, Any]:
    state_binding = {
        "run_id": "outer_run_001",
        "execution_run_id": "outer_run_001_01",
        "iteration_id": "iter_001",
        "topic_id": "topic_agent_systems",
        "dossier_id": "dossier_agent_systems",
        "dossier_snapshot_sha256": "a" * 64,
        "context_compaction_manifest_sha256": "b" * 64,
    }
    analysis_artifact = {
        "research_problem_reframe": "Test a bounded agent-system mechanism.",
        "next_exploration_tasks": [
            {"task": "Collect a falsifying benchmark result."}
        ],
    }
    attestation = {
        "schema_version": 1,
        "state_binding": state_binding,
        "analysis_artifact_sha256": _canonical_sha256(analysis_artifact),
    }
    return {
        "state_binding": state_binding,
        "state_binding_hmac_sha256": _state_binding_hmac(
            TASK11_KEY,
            state_binding,
        ),
        "analysis_artifact": analysis_artifact,
        "state_attestation": attestation,
        "state_attestation_hmac_sha256": _state_binding_hmac(
            TASK11_KEY,
            attestation,
        ),
    }


def _write_attested_iteration_state(tmp_path: Path, state: dict[str, Any]) -> Path:
    path = tmp_path / "attested-state.json"
    path.write_text(json.dumps(state), encoding="utf-8")
    return path


def test_iteration_state_attestation_verifies_with_harness_environment_key(
    tmp_path: Path,
    monkeypatch,
) -> None:
    verifier = getattr(depth_runner, "load_verified_expert_lens_iteration_state", None)
    assert callable(verifier), "public Expert Lens state verifier is missing"
    monkeypatch.setenv("GETINFO_HARNESS_INTEGRITY_KEY", TASK11_KEY.hex())
    state = _attested_iteration_state()

    verified = verifier(
        path=_write_attested_iteration_state(tmp_path, state),
        expected_topic_id="topic_agent_systems",
        expected_outer_run_id="outer_run_001",
        expected_iteration_id="iter_001",
        expected_dossier_id="dossier_agent_systems",
        expected_dossier_snapshot_sha256="a" * 64,
    )

    assert verified == state


@pytest.mark.parametrize(
    ("expected_field", "expected_value"),
    [
        ("expected_topic_id", "topic_stale"),
        ("expected_outer_run_id", "outer_run_stale"),
        ("expected_iteration_id", "iter_stale"),
        ("expected_dossier_id", "dossier_stale"),
        ("expected_dossier_snapshot_sha256", "c" * 64),
    ],
)
def test_iteration_state_attestation_rejects_stale_identity_binding(
    tmp_path: Path,
    expected_field: str,
    expected_value: str,
) -> None:
    verifier = getattr(depth_runner, "load_verified_expert_lens_iteration_state", None)
    assert callable(verifier), "public Expert Lens state verifier is missing"
    expected = {
        "expected_topic_id": "topic_agent_systems",
        "expected_outer_run_id": "outer_run_001",
        "expected_iteration_id": "iter_001",
        "expected_dossier_id": "dossier_agent_systems",
        "expected_dossier_snapshot_sha256": "a" * 64,
    }
    expected[expected_field] = expected_value

    with pytest.raises(ValueError, match="binding mismatch"):
        verifier(
            path=_write_attested_iteration_state(
                tmp_path,
                _attested_iteration_state(),
            ),
            integrity_key=TASK11_KEY,
            **expected,
        )


@pytest.mark.parametrize("mutation", ["missing", "unsigned", "analysis_artifact"])
def test_iteration_state_attestation_rejects_unsigned_or_tampered_state(
    tmp_path: Path,
    mutation: str,
) -> None:
    verifier = getattr(depth_runner, "load_verified_expert_lens_iteration_state", None)
    assert callable(verifier), "public Expert Lens state verifier is missing"
    state = _attested_iteration_state()
    if mutation == "missing":
        path = tmp_path / "missing-state.json"
    elif mutation == "unsigned":
        state.pop("state_attestation_hmac_sha256")
        path = _write_attested_iteration_state(tmp_path, state)
    else:
        state["analysis_artifact"]["next_exploration_tasks"][0]["task"] = (
            "Run an attacker-selected follow-up."
        )
        path = _write_attested_iteration_state(tmp_path, state)

    with pytest.raises(ValueError, match="attestation"):
        verifier(
            path=path,
            expected_topic_id="topic_agent_systems",
            expected_outer_run_id="outer_run_001",
            expected_iteration_id="iter_001",
            expected_dossier_id="dossier_agent_systems",
            expected_dossier_snapshot_sha256="a" * 64,
            integrity_key=TASK11_KEY,
        )


def test_depth_iteration_requires_explicit_topic_id_when_requested(
    tmp_path: Path,
) -> None:
    with pytest.raises(ValueError, match="explicit topic_id"):
        run_expert_lens_depth_iteration(
            signal_context={"title": "Missing topic", "topics": ["agents"]},
            expert_corpus_documents=[],
            source_document_chunks=[],
            idea_signatures=[],
            artifact_dir=tmp_path,
            run_id="missing_topic_test",
            integrity_key=TASK11_KEY,
            require_explicit_topic_id=True,
        )


def test_non_loop_average_preserves_small_quality_regression() -> None:
    evaluation = {
        "dimensions": [
            {"dimension": f"dimension_{index}", "score": 9.99 if index == 0 else 10.0}
            for index in range(11)
        ]
        + [{"dimension": "loop_closure", "score": 0.0}]
    }

    assert _non_loop_average_score(evaluation) < 10.0


def test_reanalysis_requires_new_evidence_in_model_outputs(tmp_path: Path) -> None:
    state_path = tmp_path / "state.json"
    state_path.write_text(
        json.dumps(
            {
                "context_envelope": {
                    "receipt": {"chunk_ids": ["new_chunk"]},
                    "chunks": [
                        {
                            "chunk_id": "new_chunk",
                            "evidence_ids": ["new_evidence"],
                            "text": "new evidence body",
                        }
                    ],
                },
                "neutral_output": {
                    "key_claims": [
                        {"claim": "The old evidence still controls.", "evidence_ids": ["old_chunk"]}
                    ]
                },
                "contributions": [],
                "operator_debate": {},
                "analysis_artifact": {},
            }
        ),
        encoding="utf-8",
    )

    assert _reanalyzed_new_evidence_ids(
        result={"state_path": str(state_path)},
        new_evidence_ids=["new_evidence"],
    ) == []


def test_reanalysis_rejects_output_reference_not_admitted_to_context(tmp_path: Path) -> None:
    state_path = tmp_path / "state.json"
    state_path.write_text(
        json.dumps(
            {
                "context_envelope": {"chunks": []},
                "neutral_output": {
                    "key_claims": [
                        {
                            "claim": "A model can name an id it never received.",
                            "evidence_ids": ["claimed_but_absent"],
                        }
                    ]
                },
                "contributions": [],
                "operator_debate": {},
                "analysis_artifact": {},
            }
        ),
        encoding="utf-8",
    )

    assert _reanalyzed_new_evidence_ids(
        result={"state_path": str(state_path)},
        new_evidence_ids=["claimed_but_absent"],
    ) == []


def test_reanalysis_does_not_count_duplicate_alias_admission(tmp_path: Path) -> None:
    state_path = tmp_path / "state.json"
    state_path.write_text(
        json.dumps(
            {
                "context_envelope": {
                    "receipt": {"chunk_ids": ["old_canonical"]},
                    "chunks": [
                        {
                            "chunk_id": "old_canonical",
                            "evidence_ids": ["old_canonical"],
                            "text": "identical evidence body",
                        }
                    ],
                },
                "context_compaction": {
                    "selected_chunks": [
                        {
                            "canonical_chunk_id": "old_canonical",
                            "alias_chunk_ids": ["new_alias"],
                        }
                    ]
                },
                "neutral_output": {
                    "key_claims": [
                        {"claim": "Old content cited.", "evidence_ids": ["old_canonical"]}
                    ]
                },
                "contributions": [],
                "operator_debate": {},
                "analysis_artifact": {},
            }
        ),
        encoding="utf-8",
    )

    assert _reanalyzed_new_evidence_ids(
        result={"state_path": str(state_path)},
        new_evidence_ids=["new_alias"],
    ) == []


def test_reanalysis_does_not_count_id_only_echoed_in_next_exploration_tasks(
    tmp_path: Path,
) -> None:
    state_path = tmp_path / "state.json"
    state_path.write_text(
        json.dumps(
            {
                "context_envelope": {
                    "chunks": [
                        {
                            "chunk_id": "new_chunk",
                            "evidence_ids": ["new_evidence"],
                            "text": "new evidence body",
                        }
                    ]
                },
                "neutral_output": {},
                "contributions": [],
                "operator_debate": {},
                "analysis_artifact": {
                    "next_exploration_tasks": [
                        {
                            "task": "Explore the new source later.",
                            "evidence_ids": ["new_evidence"],
                        }
                    ]
                },
            }
        ),
        encoding="utf-8",
    )

    assert _reanalyzed_new_evidence_ids(
        result={"state_path": str(state_path)},
        new_evidence_ids=["new_evidence"],
    ) == []


def test_reanalysis_does_not_count_id_only_listed_in_nested_source_inventory(
    tmp_path: Path,
) -> None:
    state_path = tmp_path / "state.json"
    state_path.write_text(
        json.dumps(
            {
                "context_envelope": {
                    "chunks": [
                        {
                            "chunk_id": "new_chunk",
                            "evidence_ids": ["new_evidence"],
                            "text": "new evidence body",
                        }
                    ]
                },
                "neutral_output": {
                    "key_claims": [
                        {
                            "claim": "The claim itself does not cite the new evidence.",
                            "source_inventory": {
                                "evidence_ids": ["new_evidence"]
                            },
                        }
                    ]
                },
                "contributions": [],
                "operator_debate": {},
                "analysis_artifact": {},
            }
        ),
        encoding="utf-8",
    )

    assert _reanalyzed_new_evidence_ids(
        result={"state_path": str(state_path)},
        new_evidence_ids=["new_evidence"],
    ) == []


def test_reanalysis_counts_new_evidence_supporting_substantive_claim(
    tmp_path: Path,
) -> None:
    state_path = tmp_path / "state.json"
    state_path.write_text(
        json.dumps(
            {
                "context_envelope": {
                    "chunks": [
                        {
                            "chunk_id": "new_chunk",
                            "evidence_ids": ["new_evidence"],
                            "text": "new evidence body",
                        }
                    ]
                },
                "neutral_output": {
                    "key_claims": [
                        {
                            "claim": "The new evidence changes the bounded mechanism.",
                            "evidence_ids": ["new_evidence"],
                        }
                    ]
                },
                "contributions": [],
                "operator_debate": {},
                "analysis_artifact": {},
            }
        ),
        encoding="utf-8",
    )

    assert _reanalyzed_new_evidence_ids(
        result={"state_path": str(state_path)},
        new_evidence_ids=["new_evidence"],
    ) == ["new_evidence"]


def test_improvement_rejects_new_id_wrapping_duplicate_content() -> None:
    old_chunk = {
        "chunk_id": "old_chunk",
        "document_id": "old_document",
        "evidence_id": "old_evidence",
        "source_url": "https://example.com/old",
        "title": "Old evidence",
        "text": "the exact same evidence body",
    }
    new_chunk = {
        **old_chunk,
        "chunk_id": "new_chunk",
        "document_id": "new_document",
        "evidence_id": "new_evidence",
        "source_url": "https://example.com/new",
        "title": "Rewrapped evidence",
    }
    result = _validated_improvement_result(
        raw={
            "status": "completed",
            "completed_task_ids": ["depth_loop_loop_closure"],
            "new_evidence_ids": ["new_chunk"],
            "receipts": [
                {
                    "task_id": "depth_loop_loop_closure",
                    "status": "validated",
                    "evidence_ids": ["new_chunk"],
                }
            ],
            "expert_corpus_documents": [],
            "source_document_chunks": [old_chunk, new_chunk],
            "idea_signatures": [],
        },
        evaluation={
            "next_loop_tasks": [{"task_id": "depth_loop_loop_closure"}]
        },
        prior_evidence_ids=_loop_evidence_identity_ids(
            expert_corpus_documents=[],
            source_document_chunks=[old_chunk],
            idea_signatures=[],
        ),
    )

    assert result is None


def test_improvement_rejects_self_reported_receipt_without_evidence_bundle(
    tmp_path: Path,
) -> None:
    new_chunk = {
        "chunk_id": "new_chunk",
        "document_id": "new_document",
        "evidence_id": "new_evidence",
        "source_url": "https://example.com/new",
        "title": "New evidence",
        "text": "new independently captured evidence body",
    }

    result = _validated_improvement_result(
        raw={
            "status": "completed",
            "completed_task_ids": ["depth_loop_loop_closure"],
            "new_evidence_ids": ["new_chunk"],
            "receipts": [
                {
                    "task_id": "depth_loop_loop_closure",
                    "status": "validated",
                    "evidence_ids": ["new_chunk"],
                }
            ],
            "expert_corpus_documents": [],
            "source_document_chunks": [new_chunk],
            "idea_signatures": [],
        },
        evaluation={
            "next_loop_tasks": [{"task_id": "depth_loop_loop_closure"}]
        },
        prior_evidence_ids=set(),
        receipt_root=tmp_path,
    )

    assert result is None


def test_improvement_accepts_topic_bound_hashed_loop_evidence_bundle(
    tmp_path: Path,
) -> None:
    new_chunk = {
        "chunk_id": "new_chunk",
        "document_id": "new_document",
        "evidence_id": "new_evidence",
        "source_url": "https://example.com/new",
        "title": "New evidence",
        "text": "new independently captured evidence body",
    }
    normalized_sha256 = _canonical_sha256(
        {
            "content_sha256": __import__("hashlib").sha256(
                new_chunk["text"].encode("utf-8")
            ).hexdigest(),
            "source_ref": new_chunk["source_url"],
            "semantic_scope": {
                "kind": "source_chunk",
                "lens_id": "",
                "source_type": "",
                "title": new_chunk["title"],
            },
        }
    )
    causal_binding = {
        "topic_id": "topic_agent_systems",
        "dossier_id": "dossier_agent_systems",
        "dossier_snapshot_sha256": "d" * 64,
        "origin_run_id": "run_parent:expert_lens_closure:abc",
        "parent_run_id": "run_parent",
        "iteration_id": "iteration_01",
        "iteration_state_binding_sha256": "e" * 64,
        "exploration_task_ids": ["task_exact"],
        "investigation_receipt_ids": ["investigation_exact"],
        "normalized_event_ids_by_task": {"task_exact": ["event_exact"]},
    }
    bundle = {
        "schema_version": 2,
        "status": "completed_validated",
        "task_id": "depth_loop_loop_closure",
        "causal_binding": causal_binding,
        "evidence_ids": ["new_chunk"],
        "evidence_fingerprints": {"new_chunk": normalized_sha256},
        "records": [
            {
                "evidence_id": "new_chunk",
                "source_url": new_chunk["source_url"],
                "content_sha256": __import__("hashlib").sha256(
                    new_chunk["text"].encode("utf-8")
                ).hexdigest(),
                "fingerprint_sha256": normalized_sha256,
            }
        ],
    }
    bundle_path = tmp_path / "evidence-bundle.json"
    bundle_bytes = json.dumps(
        bundle, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    bundle_path.write_bytes(bundle_bytes)

    result = _validated_improvement_result(
        raw={
            "status": "completed",
            "completed_task_ids": ["depth_loop_loop_closure"],
            "new_evidence_ids": ["new_chunk"],
            "receipts": [
                {
                    "task_id": "depth_loop_loop_closure",
                    "status": "validated",
                    "evidence_ids": ["new_chunk"],
                    "investigation_receipt_ids": ["investigation_exact"],
                    "causal_binding": causal_binding,
                    "evidence_bundle_path": str(bundle_path),
                    "evidence_bundle_sha256": __import__("hashlib").sha256(
                        bundle_bytes
                    ).hexdigest(),
                }
            ],
            "expert_corpus_documents": [],
            "source_document_chunks": [new_chunk],
            "idea_signatures": [],
            "metadata": {"causal_binding": causal_binding},
        },
        evaluation={
            "next_loop_tasks": [{"task_id": "depth_loop_loop_closure"}]
        },
        prior_evidence_ids=set(),
        receipt_root=tmp_path,
        expected_causal_binding={
            "topic_id": "topic_agent_systems",
            "dossier_id": "dossier_agent_systems",
            "dossier_snapshot_sha256": "d" * 64,
            "parent_run_id": "run_parent",
            "iteration_id": "iteration_01",
        },
    )

    assert result is not None
    assert result["new_evidence_fingerprints"] == {
        "new_chunk": normalized_sha256
    }


def test_improvement_rejects_loop_bundle_with_replayed_iteration_binding(
    tmp_path: Path,
) -> None:
    new_chunk = {
        "chunk_id": "new_chunk",
        "document_id": "new_document",
        "source_url": "https://example.com/new",
        "title": "New evidence",
        "text": "new independently captured evidence body",
    }
    evidence_bundle = write_improvement_evidence_bundle(
        artifact_dir=tmp_path,
        task_id="depth_loop_loop_closure",
        new_evidence_ids=["new_chunk"],
        expert_corpus_documents=[],
        source_document_chunks=[new_chunk],
        causal_binding={
            "topic_id": "topic_agent_systems",
            "dossier_id": "dossier_agent_systems",
            "dossier_snapshot_sha256": "d" * 64,
            "origin_run_id": "run_parent:expert_lens_closure:old",
            "parent_run_id": "run_parent",
            "iteration_id": "iteration_old",
            "iteration_state_binding_sha256": "e" * 64,
            "exploration_task_ids": ["task_exact"],
            "investigation_receipt_ids": ["investigation_exact"],
            "normalized_event_ids_by_task": {"task_exact": ["event_exact"]},
        },
    )
    assert evidence_bundle is not None
    replayed_binding = json.loads(
        Path(evidence_bundle["evidence_bundle_path"]).read_text(encoding="utf-8")
    )["causal_binding"]

    result = _validated_improvement_result(
        raw={
            "status": "completed",
            "completed_task_ids": ["depth_loop_loop_closure"],
            "new_evidence_ids": ["new_chunk"],
            "receipts": [
                {
                    "task_id": "depth_loop_loop_closure",
                    "status": "validated",
                    "evidence_ids": ["new_chunk"],
                    "investigation_receipt_ids": ["investigation_exact"],
                    "causal_binding": replayed_binding,
                    **evidence_bundle,
                }
            ],
            "expert_corpus_documents": [],
            "source_document_chunks": [new_chunk],
            "idea_signatures": [],
            "metadata": {"causal_binding": replayed_binding},
        },
        evaluation={
            "next_loop_tasks": [{"task_id": "depth_loop_loop_closure"}]
        },
        prior_evidence_ids=set(),
        receipt_root=tmp_path,
        expected_causal_binding={
            "topic_id": "topic_agent_systems",
            "dossier_id": "dossier_agent_systems",
            "dossier_snapshot_sha256": "d" * 64,
            "parent_run_id": "run_parent",
            "iteration_id": "iteration_01",
        },
    )

    assert result is None


def _rich_text(label: str, repeats: int = 80) -> str:
    return " ".join(f"{label} mechanism experiment evidence transfer falsification {i}" for i in range(repeats))


def _strong_lens_output(evidence_pack: dict[str, Any], marker: str) -> dict:
    lens_packet = evidence_pack["lens_packet"]
    contract = lens_packet["typed_contribution_contract"]
    governed_scope = evidence_pack["governed_scope"]
    chunk_ids = list(contract["operator_evidence_chunk_ids"])
    source_urls = [
        chunk["source_url"]
        for chunk in lens_packet["expert_corpus_chunks"]
        if chunk["chunk_id"] in chunk_ids
    ]
    return {
        "contribution_id": f"contribution_{contract['operator_id']}",
        "operator_id": contract["operator_id"],
        "task_id": contract["task_id"],
        "research_object_kind": contract["research_object_kind"],
        "claims": [
            {
                "claim_id": f"claim_{contract['operator_id']}",
                "text": f"{marker} isolates a bounded mechanism with an inspectable failure trace.",
                "evidence_chunk_ids": [chunk_ids[0]],
            }
        ],
        "mechanism": f"{marker} links the bounded research object to an observable intervention trace.",
        "hypothesis": f"Changing the {marker} variable will improve a fixed metric against the governed baseline.",
        "experiment": {
            "variables": [f"{marker} intervention"],
            "baselines": [f"{marker} fixed baseline"],
            "metrics": [f"{marker} validated delta"],
            "falsifiers": [f"no {marker} improvement over baseline"],
        },
        "evidence_chunk_ids": chunk_ids,
        "context_id": governed_scope["context_id"],
        "context_receipt_sha256": governed_scope["context_receipt_sha256"],
        "conflicts": [f"{marker} may conflict with a neighboring operator assumption"],
        "next_questions": [f"Which boundary condition reverses the {marker} result?"],
        "answer_markdown": _rich_text(marker, 80),
        "key_claims": [{"claim": f"{marker} claim {i}", "evidence_chunk_ids": [chunk_ids[0]]} for i in range(5)],
        "research_hypotheses": [{"hypothesis": f"{marker} hypothesis {i}", "falsification": "ablation"} for i in range(3)],
        "experiment_ideas": [{"title": f"{marker} experiment {i}", "metric": "transfer delta"} for i in range(2)],
        "method_transfer": [{"from": marker, "to": "new domain"}, {"from": "workflow", "to": marker}],
        "cognitive_operator_output": {
            "operator_id": contract["operator_id"],
            "research_object": f"{marker} research object",
            "operator_steps": [
                f"extract {marker} mechanism",
                f"turn {marker} into an experiment",
                f"test {marker} under a falsification condition",
            ],
            "unique_contribution": f"{marker} contributes a different research object beyond the neutral baseline.",
            "experiment_shape": f"{marker} operator experiment with baseline, metric, and trace.",
            "falsification": f"{marker} fails if it does not improve experiment specificity or transfer.",
        },
        "blind_spots": [{"risk": "negative result missing"}, {"risk": "benchmark leakage"}],
        "source_urls": source_urls,
        "uncertainty": ["medium; requires stronger corpus evidence"],
    }


def _strong_experiment(index: int) -> dict:
    return {
        "title": f"Experiment {index}",
        "dataset": "curated benchmark slice",
        "baselines": ["retrieval-only baseline"],
        "metrics": ["validated insight gain"],
        "variables": [f"governed operator intervention {index}"],
        "falsifiers": ["no validated insight gain over baseline"],
        "baseline": ["retrieval-only baseline"],
        "metric": ["validated insight gain"],
        "code_plan": "implement runner, trace logger, and ablation switch",
        "model_or_system": "shared-context expert-lens workflow",
        "compute_estimate": "single workstation or small VPS",
        "minimal_experiment": "run ten signals through baseline and lens workflow",
        "expected_result": "lens workflow produces more falsifiable experiments",
        "falsification": "fails if experiments are not more specific than baseline",
    }


def _strong_debate(evidence_pack: dict[str, Any]) -> dict:
    contributions = evidence_pack["contributions"]
    operator_ids = [item["operator_id"] for item in contributions]
    contribution_ids = [item["contribution_id"] for item in contributions]
    chunks_by_operator = {
        item["operator_id"]: list(item["evidence_chunk_ids"])
        for item in contributions
    }
    def owned(ids: list[str]) -> list[str]:
        return [chunks_by_operator[operator_id][0] for operator_id in ids]

    experiments = []
    pairs = [operator_ids[:2], operator_ids[1:3], [operator_ids[0], operator_ids[2]]]
    for index, pair in enumerate(pairs, start=10):
        experiments.append(
            {
                **_strong_experiment(index),
                "experiment_id": f"combined_experiment_{index}",
                "operator_ids": pair,
                "evidence_chunk_ids": owned(pair),
            }
        )
    governed_scope = evidence_pack["governed_scope"]
    receipt = governed_scope["context_receipt_sha256"]
    return {
        "debate_id": "debate_governed_runner",
        "context_id": governed_scope["context_id"],
        "context_receipt_sha256": receipt,
        "consensus": [
            {
                "text": f"consensus {index} preserves operator-specific evidence ownership",
                "operator_ids": [operator_id],
                "evidence_chunk_ids": owned([operator_id]),
            }
            for index, operator_id in enumerate(operator_ids)
        ],
        "disagreements": [
            {
                "issue": f"incompatible intervention axis {index}",
                "positions": ["instrument the current mechanism", "replace the mechanism"],
                "operator_ids": pair,
                "evidence_chunk_ids": owned(pair),
            }
            for index, pair in enumerate(pairs[:2])
        ],
        "rejected_claims": [
            {
                "text": f"unsupported generalization {index}",
                "reason": "the owned evidence requires a bounded falsification test",
                "operator_ids": [operator_id],
                "evidence_chunk_ids": owned([operator_id]),
            }
            for index, operator_id in enumerate(operator_ids[:2])
        ],
        "blind_spots": [
            {
                "text": f"uncovered boundary condition {index}",
                "operator_ids": [operator_id],
                "evidence_chunk_ids": owned([operator_id]),
            }
            for index, operator_id in enumerate(operator_ids)
        ],
        "combined_experiments": experiments,
        "operator_contribution_matrix": [
            {
                "contribution_id": item["contribution_id"],
                "operator_id": item["operator_id"],
                "added_beyond_baseline": item["mechanism"],
                "evidence_chunk_ids": item["evidence_chunk_ids"],
            }
            for item in contributions
        ],
        "winning_contribution_fragments": [
            {
                "contribution_id": item["contribution_id"],
                "claim_id": item["claims"][0]["claim_id"],
                "evidence_chunk_ids": item["claims"][0]["evidence_chunk_ids"],
            }
            for item in contributions
        ],
        "next_questions": [
            {
                "question": f"Which failure distribution reverses operator result {index}?",
                "operator_ids": [operator_id],
                "evidence_chunk_ids": owned([operator_id]),
            }
            for index, operator_id in enumerate(operator_ids)
        ],
        "critic": {
            "status": "pass",
            "context_receipt_sha256": receipt,
            "hat_swapping_detected": False,
            "scores": {
                "operator_distinctness": 0.94,
                "novelty": 0.9,
                "experiment_specificity": 0.96,
                "falsifiability": 0.95,
                "evidence_grounding": 0.98,
            },
            "findings": ["Each named operator owns at least one cited exact corpus chunk."],
            "evidence_chunk_ids": owned(operator_ids),
        },
        "source_contribution_ids": contribution_ids,
        "implementation_path": ["implement governed experiment", "run fixed baseline", "record exact receipts", "audit falsifiers"],
        "personal_research_fit": _rich_text("governed research fit", 30),
    }


def _validated_loop_history() -> list[dict[str, Any]]:
    history = [
        {
            "iteration_id": "validated_repair_01",
            "status": "completed",
            "completed_tasks": ["depth_loop_source_document_grounding"],
            "new_evidence_ids": ["source_document_repair_1"],
            "receipts": [
                {
                    "receipt_id": "receipt_source_document_repair_1",
                    "task_id": "depth_loop_source_document_grounding",
                    "status": "validated",
                    "evidence_ids": ["source_document_repair_1"],
                }
            ],
            "score_delta": 1.0,
            "baseline_average_score": 8.5,
            "observed_average_score": 9.5,
            "baseline_non_loop_average_score": 8.5,
            "observed_non_loop_average_score": 9.5,
            "quality_target_score": 9.5,
            "reanalyzed_evidence_ids": ["source_document_repair_1"],
            "reanalyzed_evidence_count": 1,
            "reanalyzed_with_new_evidence": True,
            "evidence_references": {
                "source_document_repair_1": [
                    "neutral_output.key_claims[0].evidence_ids[0]"
                ]
            },
        }
    ]
    item = history[0]
    attestation = {
        "schema_version": 1,
        "baseline_iteration_id": item["iteration_id"],
        "observed_iteration_id": "validated_repair_02",
        "completed_tasks": item["completed_tasks"],
        "new_evidence_ids": item["new_evidence_ids"],
        "reanalyzed_evidence_ids": item["reanalyzed_evidence_ids"],
        "reanalyzed_evidence_count": item["reanalyzed_evidence_count"],
        "evidence_references": item["evidence_references"],
        "score_delta": item["score_delta"],
        "baseline_non_loop_average_score": item["baseline_non_loop_average_score"],
        "observed_non_loop_average_score": item["observed_non_loop_average_score"],
        "quality_target_score": item["quality_target_score"],
        "baseline_state_projection_sha256": "a" * 64,
        "observed_state_projection_sha256": "b" * 64,
        "baseline_non_loop_evaluation_sha256": "c" * 64,
        "observed_non_loop_evaluation_sha256": "d" * 64,
        "improvement_receipt_sha256": "e" * 64,
        "receipts_sha256": _canonical_sha256(item["receipts"]),
    }
    item["closure_attestation"] = attestation
    item["closure_attestation_hmac_sha256"] = _loop_closure_attestation_hmac(
        TASK11_KEY,
        attestation,
    )
    return history


def _strong_corpus() -> list[dict]:
    docs: list[dict] = []
    markers = {
        "minimal_builder_systems_lens": "build eval runnable loop trace",
        "world_model_causal_lens": "world causal predictive planning state",
        "representation_ablation_lens": "ablation metric representation benchmark",
    }
    for lens_id, marker in markers.items():
        for index in range(8):
            docs.append(
                {
                    "id": f"{lens_id}_doc_{index}",
                    "document_id": f"{lens_id}_doc_{index}",
                    "evidence_id": f"{lens_id}_evidence_{index}",
                    "lens_id": lens_id,
                    "document_type": ["paper", "blog", "talk", "github"][index % 4],
                    "trust_tier": "official" if index == 0 else "primary",
                    "source_url": f"https://example.com/{lens_id}/{index}",
                    "title": f"{lens_id} document {index}",
                    "text": _rich_text(marker, 8),
                    "source_kind": ["paper", "blog", "talk", "github"][index % 4],
                    "corpus_role": "verified_public_work",
                    "method_evidence_eligible": True,
                    "primary_source": True,
                    "valid_from": "2024-01-01",
                    "valid_to": None,
                    "method_signal": f"{marker} with controlled variables and explicit failure conditions",
                    "negative_evidence": index % 2 == 1,
                    "confidence": 0.9,
                    "provenance": {"source_title": f"source {index}", "profile_seed": False},
                }
            )
    return docs


def _strong_chunks() -> list[dict]:
    return [
        {
            "chunk_id": f"chunk_{i}",
            "document_id": f"doc_{i}",
            "source_url": f"https://example.com/source/{i % 6}",
            "title": f"Source chunk {i}",
            "text": _rich_text(f"chunk {i}", 3),
        }
        for i in range(16)
    ]


def _profiles() -> list[dict[str, Any]]:
    allowed = {"minimal_builder_systems_lens", "world_model_causal_lens", "representation_ablation_lens"}
    return [profile for profile in load_expert_lens_profiles() if profile["id"] in allowed]


def _duplicate_heavy_source_chunks() -> list[dict[str, Any]]:
    chunks: list[dict[str, Any]] = []
    for source_index in range(12):
        source_url = f"https://example.com/kernel-source/{source_index}"
        text = _rich_text(f"kernel source {source_index} build benchmark ablation", 4)
        for duplicate_index in range(5):
            chunks.append(
                {
                    "chunk_id": f"kernel_source_{source_index}_copy_{duplicate_index}",
                    "document_id": f"kernel_document_{source_index}",
                    "evidence_id": f"kernel_evidence_{source_index}",
                    "source_url": source_url,
                    "title": f"Kernel source {source_index}",
                    "text": text,
                    "trust_tier": "official",
                }
            )
    return chunks


def test_governed_context_compacts_exact_duplicates_deterministically() -> None:
    signal = {
        "dossier_id": "dossier_context_compaction",
        "title": "Kernel design agent benchmark loop",
        "summary": "Build a runnable kernel optimization loop with ablations and falsifiable metrics.",
        "topics": ["kernel", "build", "benchmark", "ablation"],
        "source_url": "https://example.com/signal",
        "as_of": "2026-07-21",
    }
    source_chunks = _duplicate_heavy_source_chunks()

    governed, expert_chunks, context, manifest = _build_governed_context(
        signal_context=signal,
        source_document_chunks=source_chunks,
        expert_corpus_documents=_strong_corpus(),
    )
    reversed_result = _build_governed_context(
        signal_context=signal,
        source_document_chunks=list(reversed(source_chunks)),
        expert_corpus_documents=list(reversed(_strong_corpus())),
    )

    assert manifest["input_chunk_count"] == 84
    assert manifest["duplicate_chunk_count"] >= 48
    assert len(context.chunks) <= 36
    assert sum(chunk.char_count for chunk in context.chunks) <= 18_000
    assert manifest["manifest_sha256"] == reversed_result[3]["manifest_sha256"]
    assert list(context.receipt.chunk_ids) == list(reversed_result[2].receipt.chunk_ids)
    assert set(governed["source_chunk_ids"]).issubset(context.receipt.chunk_ids)
    assert {chunk["chunk_id"] for chunk in expert_chunks}.issubset(context.receipt.chunk_ids)
    assert manifest["omitted_chunks"]

    selected_by_lens: dict[str, list[dict[str, Any]]] = {}
    for chunk in expert_chunks:
        selected_by_lens.setdefault(str(chunk["lens_id"]), []).append(chunk)
    assert set(selected_by_lens) == {
        "minimal_builder_systems_lens",
        "world_model_causal_lens",
        "representation_ablation_lens",
    }
    for chunks in selected_by_lens.values():
        assert any(chunk["primary_source"] and not chunk["negative_evidence"] for chunk in chunks)
        assert any(chunk["negative_evidence"] for chunk in chunks)


def test_governed_context_uses_smaller_lens_anchor_when_top_candidate_does_not_fit() -> None:
    signal = {
        "dossier_id": "dossier_anchor_fallback",
        "title": "Kernel design agent benchmark loop",
        "summary": "Build a runnable kernel optimization loop with ablations and falsifiable metrics.",
        "topics": ["kernel", "build", "benchmark", "ablation"],
        "source_url": "https://example.com/signal",
        "as_of": "2026-07-21",
    }
    corpus = _strong_corpus()
    for negative, suffix in ((False, "primary"), (True, "contrasting")):
        corpus.append(
            {
                "id": f"representation_oversized_{suffix}",
                "chunk_id": f"representation_oversized_{suffix}",
                "document_id": f"representation_oversized_{suffix}",
                "evidence_id": f"representation_oversized_{suffix}",
                "lens_id": "representation_ablation_lens",
                "document_type": "paper",
                "trust_tier": "primary",
                "source_url": f"https://example.com/representation/{suffix}",
                "title": f"Oversized {suffix} evidence",
                "text": (
                    "kernel design agent benchmark loop build runnable ablation falsifiable metrics "
                    * 180
                ),
                "source_kind": "paper",
                "corpus_role": "verified_public_work",
                "method_evidence_eligible": True,
                "primary_source": True,
                "valid_from": "2024-01-01",
                "valid_to": None,
                "method_signal": "controlled representation ablation with a fixed benchmark",
                "negative_evidence": negative,
                "confidence": 0.95,
                "provenance": {"profile_seed": False},
            }
        )

    _, expert_chunks, context, manifest = _build_governed_context(
        signal_context=signal,
        source_document_chunks=_strong_chunks(),
        expert_corpus_documents=corpus,
    )

    selected_ids = {chunk["chunk_id"] for chunk in expert_chunks}
    representation = [
        chunk
        for chunk in expert_chunks
        if chunk["lens_id"] == "representation_ablation_lens"
    ]
    assert "representation_oversized_primary" not in selected_ids
    assert "representation_oversized_contrasting" not in selected_ids
    assert any(chunk["primary_source"] and not chunk["negative_evidence"] for chunk in representation)
    assert any(chunk["negative_evidence"] for chunk in representation)
    representation_reasons = {
        str(item["selection_reason"])
        for item in manifest["selected_chunks"]
        if item["lens_id"] == "representation_ablation_lens"
    }
    assert "expert_primary_anchor:representation_ablation_lens" in representation_reasons
    assert "expert_contrasting_anchor:representation_ablation_lens" in representation_reasons
    assert sum(chunk.char_count for chunk in context.chunks) <= 18_000
    assert manifest["selected_char_count"] <= 18_000


def test_depth_iteration_compacts_large_context_before_operator_validation(tmp_path: Path) -> None:
    def unexpected_ai(**_kwargs: Any) -> dict[str, Any]:
        raise AssertionError("AI must not run without evidence-backed expert operators")

    result = run_expert_lens_depth_iteration(
        signal_context={
            "dossier_id": "dossier_large_context",
            "title": "Kernel design agent benchmark loop",
            "summary": "Build and benchmark a kernel optimization loop.",
            "topics": ["kernel", "build", "benchmark"],
            "source_url": "https://example.com/signal",
        },
        profiles=_profiles(),
        expert_corpus_documents=[],
        source_document_chunks=_duplicate_heavy_source_chunks(),
        idea_signatures=[],
        artifact_dir=tmp_path,
        run_id="large_context_compaction_test",
        ai_runner=unexpected_ai,
        iteration_id="iter_large_context",
    )

    assert result["status"] == "fail"
    assert result["blocked_reason"] == "insufficient_evidence_backed_operators"
    manifest_path = tmp_path / "expert-lens-depth-run" / "iter_large_context" / "governance" / "context-compaction.json"
    assert manifest_path.exists()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["input_chunk_count"] == 60
    assert manifest["selected_chunk_count"] <= 36


def _write_dynamic_agent_config(tmp_path: Path) -> Path:
    config_path = tmp_path / "research-agents.yaml"
    config_path.write_text(
        json.dumps(
            {
                "default": {
                    "provider_chain": ["cpa_chatgpt", "gemini_api_key"],
                    "models": {"cpa_chatgpt": "gpt-5.5-high", "gemini_api_key": "gemini-2.5-pro"},
                }
            }
        ),
        encoding="utf-8",
    )
    return config_path


def test_depth_iteration_runner_executes_neutral_lens_critic_and_writes_artifacts(tmp_path: Path) -> None:
    observed_provider_cost_caps: list[str | None] = []
    observed_timeouts: list[float] = []
    observed_agent_ids: list[str] = []
    observed_source_pack_counts: list[int] = []

    def fake_ai_runner(
        *,
        agent_id: str,
        task: str,
        evidence_pack: dict[str, Any],
        output_contract: dict[str, Any],
        artifact_dir: Path,
        run_id: str,
        mode: str,
        fallback: dict[str, Any],
        timeout: float,
    ) -> dict[str, Any]:
        observed_agent_ids.append(agent_id)
        observed_provider_cost_caps.append(os.environ.get("GETINFO_MODEL_MAX_COST_USD"))
        observed_timeouts.append(timeout)
        if isinstance(evidence_pack.get("source_document_chunks"), list):
            observed_source_pack_counts.append(len(evidence_pack["source_document_chunks"]))
        if agent_id == "neutral_frontier_researcher_baseline":
            return {
                "answer_markdown": " ".join(["neutral mechanism hypothesis experiment evidence"] * 120),
                "key_claims": [{"claim": f"claim {i}", "evidence_ids": ["chunk_0"]} for i in range(5)],
                "research_hypotheses": [{"hypothesis": f"h{i}"} for i in range(3)],
                "experiment_ideas": [{"title": f"e{i}"} for i in range(2)],
                "missing_evidence": ["negative results"],
                "source_urls": ["https://example.com/a", "https://example.com/b"],
                "uncertainty": "medium",
                "_ai": {"status": "pass", "provider": "fake", "model": "fake-high"},
            }
        if agent_id == "expert_lens_worker":
            typed_contract = evidence_pack["lens_packet"]["typed_contribution_contract"]
            governed_scope = evidence_pack["governed_scope"]
            assert typed_contract["context_id"] == governed_scope["context_id"]
            assert (
                typed_contract["context_receipt_sha256"]
                == governed_scope["context_receipt_sha256"]
            )
            lens_id = evidence_pack["lens_packet"]["lens_id"]
            marker = {
                "minimal_builder_systems_lens": "builder alpha trace",
                "world_model_causal_lens": "causal beta planning",
                "representation_ablation_lens": "ablation gamma benchmark",
            }[lens_id]
            payload = _strong_lens_output(evidence_pack, marker)
            payload["_ai"] = {"status": "pass", "provider": "fake", "model": "fake-high"}
            return payload
        debate = _strong_debate(evidence_pack)
        debate["_ai"] = {"status": "pass", "provider": "fake", "model": "fake-xhigh"}
        return debate

    signal_context = {
        "run_id": "runner_test",
        "topic_id": "topic_agent_systems",
        "dossier_snapshot_sha256": "a" * 64,
        "title": "Shared-context agent research signal",
        "summary": "A signal about expert-lens RAG, debate, experiments, and loop closure.",
        "topics": ["build", "world", "ablation", "eval"],
        "source_url": "https://example.com/signal",
    }
    idea_signatures = [
        {"lens_id": "minimal_builder_systems_lens"},
        {"lens_id": "world_model_causal_lens"},
        {"lens_id": "representation_ablation_lens"},
    ]
    loop_history = _validated_loop_history()
    source_chunks = [
        *_strong_chunks(),
        *[
            {
                "chunk_id": f"irrelevant_chunk_{index}",
                "document_id": f"irrelevant_document_{index}",
                "source_url": f"https://example.com/irrelevant/{index}",
                "title": f"Irrelevant source {index}",
                "text": "unrelated archival material " * 80,
            }
            for index in range(120)
        ],
    ]
    result = run_expert_lens_depth_iteration(
        signal_context=signal_context,
        profiles=_profiles(),
        expert_corpus_documents=_strong_corpus(),
        source_document_chunks=source_chunks,
        idea_signatures=idea_signatures,
        loop_history=loop_history,
        artifact_dir=tmp_path,
        run_id="runner_test",
        ai_runner=fake_ai_runner,
        integrity_key=TASK11_KEY,
        iteration_id="iter_001",
        require_explicit_topic_id=True,
    )

    assert result["status"] == "fail"
    assert next(
        item
        for item in result["evaluation"]["dimensions"]
        if item["dimension"] == "loop_closure"
    )["status"] == "fail"
    assert Path(result["state_path"]).exists()
    assert Path(result["evaluation_path"]).exists()
    debate_artifact_path = tmp_path / "expert-lens-debate.json"
    assert debate_artifact_path.exists()
    debate_artifact = json.loads(debate_artifact_path.read_text(encoding="utf-8"))
    assert debate_artifact["run_id"] == "runner_test"
    assert debate_artifact["iteration_id"] == "iter_001"
    assert debate_artifact["lens_count"] == 3
    assert debate_artifact["combined_experiment_count"] >= 3
    assert debate_artifact["provider_status"] == "ready"
    assert debate_artifact["blocked_reason"] == ""
    state = json.loads(Path(result["state_path"]).read_text(encoding="utf-8"))
    assert state["state_attestation"] == {
        "schema_version": 1,
        "state_binding": state["state_binding"],
        "analysis_artifact_sha256": _canonical_sha256(state["analysis_artifact"]),
    }
    assert depth_runner.load_verified_expert_lens_iteration_state(
        path=result["state_path"],
        expected_topic_id="topic_agent_systems",
        expected_outer_run_id="runner_test",
        expected_iteration_id="iter_001",
        expected_dossier_id=state["state_binding"]["dossier_id"],
        expected_dossier_snapshot_sha256="a" * 64,
        integrity_key=TASK11_KEY,
    ) == state
    assert len(state["lens_outputs"]) == 3
    assert len(state["contributions"]) == 3
    assert state["operator_selection"]["status"] == "ready"
    assert state["debate_output"]["status"] == "validated"
    assert state["operator_debate"]["status"] == "validated"
    assert state["context_envelope"]["receipt"]["receipt_sha256"] == state["operator_selection"]["context_receipt_sha256"]
    assert "https://example.com/signal" not in {
        citation["source_url"]
        for contribution in state["contributions"]
        for citation in contribution["corpus_citations"]
    }
    assert "survived_critique" not in json.dumps(state["debate_output"], sort_keys=True)
    assert state["execution_trace"][-1]["agent_id"] == "expert_lens_cross_debate_critic"
    governed = state["governed_executions"]
    assert [item["stage"] for item in governed] == [
        "neutral_baseline",
        "operator:minimal_build_loop_operator",
        "operator:predictive_state_causal_operator",
        "operator:representation_ablation_operator",
        "operator_debate",
    ]
    assert all(item["status"] == "completed_validated" for item in governed)
    assert all(item["permit_id"] and item["context_receipt_sha256"] for item in governed)
    assert all(item["allowed_tools"] == [] for item in governed)
    assert all(0 < item["model_cost_usd"] <= item["max_cost_usd"] for item in governed)
    assert set(observed_provider_cost_caps) == {"0.05"}
    assert set(observed_timeouts) == {900.0}
    assert observed_source_pack_counts
    assert max(observed_source_pack_counts) < len(source_chunks)
    full_chunk_ids = set(state["context_envelope"]["receipt"]["chunk_ids"])
    operator_scopes = [item for item in governed if item["stage"].startswith("operator:")]
    assert all(set(item["chunk_ids"]) < full_chunk_ids for item in operator_scopes)
    assert all(
        len([chunk_id for chunk_id in item["chunk_ids"] if chunk_id.startswith("expert_chunk_")]) <= 4
        for item in operator_scopes
    )

    model_call_count = len(observed_agent_ids)
    resumed = run_expert_lens_depth_iteration(
        signal_context=signal_context,
        profiles=_profiles(),
        expert_corpus_documents=_strong_corpus(),
        source_document_chunks=source_chunks,
        idea_signatures=idea_signatures,
        loop_history=loop_history,
        artifact_dir=tmp_path,
        run_id="runner_test",
        ai_runner=fake_ai_runner,
        integrity_key=TASK11_KEY,
        iteration_id="iter_001",
        require_explicit_topic_id=True,
    )

    assert resumed["status"] == "fail"
    assert len(observed_agent_ids) == model_call_count


def test_governance_wall_budget_covers_provider_timeout_with_bounded_grace() -> None:
    assert _governance_wall_budget(900.0) >= 900.0
    assert _governance_wall_budget(900.0) <= 960.0
    assert _governance_wall_budget(180.0) > 180.0


def test_governed_stage_identity_changes_with_evidence_and_execution_policy() -> None:
    observation = Observation(
        dossier_id="dossier_stage_identity",
        observation_id="observation_1",
        evidence_ids=("evidence_1",),
        chunk_id="chunk_1",
        text="Exact governed evidence.",
        source_ref="https://example.com/evidence",
    )
    base = _governed_stage_id(
        run_id="run_stage_identity",
        stage="operator:minimal_build_loop_operator",
        observations=[observation],
        task="Build one bounded experiment.",
        output_contract={"required_fields": ["experiment"]},
        timeout=180.0,
        reasoning_tier="high",
    )
    policy_changed = _governed_stage_id(
        run_id="run_stage_identity",
        stage="operator:minimal_build_loop_operator",
        observations=[observation],
        task="Build one bounded experiment.",
        output_contract={"required_fields": ["experiment"]},
        timeout=900.0,
        reasoning_tier="high",
    )
    evidence_changed = _governed_stage_id(
        run_id="run_stage_identity",
        stage="operator:minimal_build_loop_operator",
        observations=[
            Observation(
                dossier_id=observation.dossier_id,
                observation_id=observation.observation_id,
                evidence_ids=observation.evidence_ids,
                chunk_id=observation.chunk_id,
                text="Changed governed evidence.",
                source_ref=observation.source_ref,
            )
        ],
        task="Build one bounded experiment.",
        output_contract={"required_fields": ["experiment"]},
        timeout=180.0,
        reasoning_tier="high",
    )

    assert base != policy_changed
    assert base != evidence_changed


def test_depth_iteration_runner_preflights_dynamic_provider_before_fallback_outputs(tmp_path: Path, monkeypatch) -> None:
    config_path = _write_dynamic_agent_config(tmp_path)
    monkeypatch.setenv("GETINFO_RESEARCH_AGENTS_CONFIG", str(config_path))
    monkeypatch.delenv("CPA_API_KEY", raising=False)
    monkeypatch.delenv("GETINFO_CPA_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GETINFO_GEMINI_API_KEY", raising=False)
    monkeypatch.setattr("getinfo.intelligence.ai_agents._provider_available", lambda provider: False)

    result = run_expert_lens_depth_iteration(
        signal_context={"title": "Blocked provider signal", "summary": "provider missing for build, world-model, and ablation research", "topics": ["build", "world", "ablation"], "source_url": "https://example.com/signal"},
        profiles=_profiles(),
        expert_corpus_documents=_strong_corpus(),
        source_document_chunks=_strong_chunks(),
        idea_signatures=[
            {"lens_id": "minimal_builder_systems_lens"},
            {"lens_id": "world_model_causal_lens"},
            {"lens_id": "representation_ablation_lens"},
        ],
        artifact_dir=tmp_path,
        run_id="provider_preflight_runner_test",
        iteration_id="iter_provider_preflight",
        mode="dynamic",
    )

    assert result["status"] == "fail"
    assert result["provider_status"] == "blocked"
    assert result["blocked_reason"] == "ai_provider_missing_credentials"
    state = json.loads(Path(result["state_path"]).read_text(encoding="utf-8"))
    debate_artifact = json.loads((tmp_path / "expert-lens-debate.json").read_text(encoding="utf-8"))
    assert state["lens_outputs"] == []
    assert state["neutral_output"] == {}
    assert state["debate_output"] == {}
    assert state["provider_preflight"]["missing_agent_ids"] == [
        "neutral_frontier_researcher_baseline",
        "expert_lens_worker",
        "expert_lens_cross_debate_critic",
    ]
    assert debate_artifact["status"] == "blocked"
    assert debate_artifact["combined_experiment_count"] == 0
    assert "activate_ai_provider_after_auth.py" in debate_artifact["next_action"]
    assert any(
        task.get("task_type") == "ai_provider_readiness_repair"
        for task in result["evaluation"]["next_loop_tasks"]
    )


def test_dynamic_provider_preflight_stops_after_first_available_provider(monkeypatch) -> None:
    probes: list[str] = []
    monkeypatch.setattr(
        "getinfo.intelligence.ai_agents._agent_route",
        lambda _agent_id: {"route_id": "route_test"},
    )
    monkeypatch.setattr(
        "getinfo.intelligence.ai_agents._provider_chain",
        lambda _route: ("cpa_chatgpt", "codex"),
    )

    def provider_available(provider: str) -> bool:
        probes.append(provider)
        return provider == "cpa_chatgpt"

    monkeypatch.setattr("getinfo.intelligence.ai_agents._provider_available", provider_available)
    monkeypatch.setattr(
        "getinfo.intelligence.ai_agents._route_model_for_provider",
        lambda _route, provider: f"model-{provider}",
    )

    result = _dynamic_provider_preflight(
        ["expert_lens_worker"],
        mode="dynamic",
        ai_runner=run_ai_json_agent,
    )

    assert result["status"] == "pass"
    assert result["agents"][0]["selected_provider"] == "cpa_chatgpt"
    assert probes == ["cpa_chatgpt"]
    assert result["agents"][0]["provider_chain"] == [
        {
            "provider": "cpa_chatgpt",
            "available": True,
            "model": "model-cpa_chatgpt",
        }
    ]


def test_depth_iteration_runner_blocks_missing_source_context_before_ai(tmp_path: Path) -> None:
    def unexpected_ai(**_kwargs: Any) -> dict[str, Any]:
        raise AssertionError("AI must not run without governed source context")

    result = run_expert_lens_depth_iteration(
        signal_context={
            "title": "Missing source context",
            "summary": "Build, world-model, and ablation research without source chunks.",
            "topics": ["build", "world", "ablation"],
            "source_url": "https://example.com/signal",
        },
        profiles=_profiles(),
        expert_corpus_documents=_strong_corpus(),
        source_document_chunks=[],
        idea_signatures=[],
        artifact_dir=tmp_path,
        run_id="missing_context_runner_test",
        ai_runner=unexpected_ai,
        iteration_id="iter_missing_context",
    )

    assert result["status"] == "fail"
    assert result["blocked_reason"] == "invalid_governed_context"


def test_depth_iteration_runner_blocks_fewer_than_three_relevant_operators_before_ai(tmp_path: Path) -> None:
    def unexpected_ai(**_kwargs: Any) -> dict[str, Any]:
        raise AssertionError("AI must not run with an operator coverage gap")

    result = run_expert_lens_depth_iteration(
        signal_context={
            "title": "Builder-only signal",
            "summary": "Build a runnable loop with a visible evaluation trace.",
            "topics": ["build", "eval"],
            "source_url": "https://example.com/signal",
        },
        profiles=_profiles(),
        expert_corpus_documents=_strong_corpus(),
        source_document_chunks=_strong_chunks(),
        idea_signatures=[],
        artifact_dir=tmp_path,
        run_id="coverage_gap_runner_test",
        ai_runner=unexpected_ai,
        iteration_id="iter_coverage_gap",
    )

    assert result["status"] == "fail"
    assert result["blocked_reason"] == "insufficient_evidence_backed_operators"
    state = json.loads(Path(result["state_path"]).read_text(encoding="utf-8"))
    assert state["operator_selection"]["status"] == "blocked_coverage_gap"
    assert state["contributions"] == []


def test_depth_iteration_runner_does_not_fake_success_when_ai_falls_back(tmp_path: Path) -> None:
    def fallback_ai_runner(
        *,
        agent_id: str,
        task: str,
        evidence_pack: dict[str, Any],
        output_contract: dict[str, Any],
        artifact_dir: Path,
        run_id: str,
        mode: str,
        fallback: dict[str, Any],
        timeout: float,
    ) -> dict[str, Any]:
        return {**fallback, "_ai": {"status": "skipped_missing_credentials", "provider": "fake"}}

    result = run_expert_lens_depth_iteration(
        signal_context={"title": "Fallback signal", "summary": "fallback during build, world-model, and ablation research", "topics": ["build", "world", "ablation"], "source_url": "https://example.com/signal"},
        profiles=_profiles(),
        expert_corpus_documents=_strong_corpus(),
        source_document_chunks=_strong_chunks(),
        idea_signatures=[
            {"lens_id": "minimal_builder_systems_lens"},
            {"lens_id": "world_model_causal_lens"},
            {"lens_id": "representation_ablation_lens"},
        ],
        artifact_dir=tmp_path,
        run_id="fallback_runner_test",
        ai_runner=fallback_ai_runner,
        integrity_key=TASK11_KEY,
        iteration_id="iter_fallback",
    )

    assert result["status"] == "fail"
    assert result["provider_status"] == "blocked"
    assert result["blocked_reason"] == "ai_provider_missing_credentials"
    debate_artifact = json.loads((tmp_path / "expert-lens-debate.json").read_text(encoding="utf-8"))
    assert debate_artifact["provider_status"] == "blocked"
    assert debate_artifact["blocked_reason"] == "ai_provider_missing_credentials"
    assert "activate_ai_provider_after_auth.py" in debate_artifact["next_action"]
    assert debate_artifact["ai_trace_summary"]["status_counts"]["skipped_missing_credentials"] >= 1
    assert any(
        item["dimension"] == "live_execution_trace" and item["status"] == "fail"
        for item in result["evaluation"]["dimensions"]
    )
    readiness_tasks = [
        task
        for task in result["evaluation"]["next_loop_tasks"]
        if task.get("task_type") == "ai_provider_readiness_repair"
    ]
    assert readiness_tasks
    assert readiness_tasks[0]["readiness_command"] == "python3 scripts/ai_provider_readiness.py --profile vps_public"
    assert "GEMINI_API_KEY + optional GETINFO_GEMINI_API_MODEL" in readiness_tasks[0]["acceptable_provider_paths"]


def test_depth_iteration_runner_treats_disabled_provider_skip_as_blocked(tmp_path: Path) -> None:
    def skipped_ai_runner(
        *,
        agent_id: str,
        task: str,
        evidence_pack: dict[str, Any],
        output_contract: dict[str, Any],
        artifact_dir: Path,
        run_id: str,
        mode: str,
        fallback: dict[str, Any],
        timeout: float,
    ) -> dict[str, Any]:
        return {**fallback, "_ai": {"status": "skipped", "provider": "off"}}

    result = run_expert_lens_depth_iteration(
        signal_context={"title": "Disabled provider signal", "summary": "provider off for build, world-model, and ablation research", "topics": ["build", "world", "ablation"], "source_url": "https://example.com/signal"},
        profiles=_profiles(),
        expert_corpus_documents=_strong_corpus(),
        source_document_chunks=_strong_chunks(),
        idea_signatures=[
            {"lens_id": "minimal_builder_systems_lens"},
            {"lens_id": "world_model_causal_lens"},
            {"lens_id": "representation_ablation_lens"},
        ],
        artifact_dir=tmp_path,
        run_id="provider_off_runner_test",
        ai_runner=skipped_ai_runner,
        integrity_key=TASK11_KEY,
        iteration_id="iter_provider_off",
    )

    debate_artifact = json.loads((tmp_path / "expert-lens-debate.json").read_text(encoding="utf-8"))
    assert result["provider_status"] == "blocked"
    assert debate_artifact["provider_status"] == "blocked"
    assert debate_artifact["blocked_reason"] == "ai_provider_missing_credentials"


def test_depth_iteration_runner_blocks_partial_legacy_contribution_shapes(tmp_path: Path) -> None:
    def partial_ai_runner(
        *,
        agent_id: str,
        task: str,
        evidence_pack: dict[str, Any],
        output_contract: dict[str, Any],
        artifact_dir: Path,
        run_id: str,
        mode: str,
        fallback: dict[str, Any],
        timeout: float,
    ) -> dict[str, Any]:
        if agent_id == "neutral_frontier_researcher_baseline":
            return {
                "answer_markdown": _rich_text("neutral partial", 20),
                "key_claims": {"claim": "structured context changes research output"},
                "research_hypotheses": "structured debate can improve experiment specificity",
                "experiment_ideas": "compare structured JSON debate with unstructured chat debate",
                "missing_evidence": "needs benchmark slice",
                "source_urls": "https://example.com/signal",
                "uncertainty": {"level": "medium"},
                "_ai": {"status": "pass", "provider": "fake", "model": "fake-high"},
            }
        if agent_id == "expert_lens_worker":
            lens_id = evidence_pack["lens_packet"]["lens_id"]
            return {
                "lens_id": lens_id,
                "answer_markdown": _rich_text(lens_id, 20),
                "key_claims": {"claim": f"{lens_id} contributes a distinct operator"},
                "research_hypotheses": "lens-specific retrieval improves novelty",
                "experiment_ideas": "run an ablation over lens corpus on/off",
                "method_transfer": "transfer the lens protocol to paper reproduction planning",
                "cognitive_operator_output": {
                    "operator_id": f"{lens_id}_operator",
                    "research_object": f"{lens_id} partial research object",
                    "operator_steps": ["retrieve corpus", "generate operator", "test specificity"],
                    "unique_contribution": "partial shape still carries an explicit operator contribution",
                    "experiment_shape": "operator ablation over corpus on/off",
                    "falsification": "fails if the operator does not improve specificity",
                },
                "blind_spots": "may reward format over genuine invention",
                "source_urls": "https://example.com/source",
                "uncertainty": {"level": "medium"},
                "_ai": {"status": "pass", "provider": "fake", "model": "fake-high"},
            }
        return {
            "consensus": {"point": "structured debate needs executable evals"},
            "disagreement": {"axis": "minimal prototype versus benchmark rigor"},
            "blind_spots": "cost and semantic drift",
            "hat_swapping_risks": "lens language can become style transfer",
            "combined_experiments": {
                "title": "Structured Debate Bottleneck Test",
                "independent_variable": "communication format",
                "dependent_variables": ["specificity", "grounding"],
                "baseline": "single-pass RAG",
            },
            "operator_contribution_matrix": {
                "lens_id": "representation_ablation_lens",
                "operator": "representation_ablation_operator",
                "added_beyond_baseline": "explicit ablation variable",
            },
            "winning_lens_contributions": {"lens": "representation", "contribution": "ablation grid"},
            "rejected_lens_claims": {"claim": "persona alone improves research", "reason": "unsupported"},
            "critic_score": {"experiment_specificity": "medium"},
            "next_exploration_tasks": "build the benchmark slice",
            "_ai": {"status": "pass", "provider": "fake", "model": "fake-xhigh"},
        }

    result = run_expert_lens_depth_iteration(
        signal_context={"title": "Partial shape signal", "summary": "partial AI shapes for build, world-model, and ablation research", "topics": ["build", "world", "ablation"], "source_url": "https://example.com/signal"},
        profiles=_profiles(),
        expert_corpus_documents=_strong_corpus(),
        source_document_chunks=_strong_chunks(),
        idea_signatures=[
            {"lens_id": "minimal_builder_systems_lens"},
            {"lens_id": "world_model_causal_lens"},
            {"lens_id": "representation_ablation_lens"},
        ],
        artifact_dir=tmp_path,
        run_id="partial_shape_runner_test",
        ai_runner=partial_ai_runner,
        integrity_key=TASK11_KEY,
        iteration_id="iter_partial_shape",
    )

    assert result["status"] == "fail"
    assert result["blocked_reason"] == "operator_contribution_validation_failed"
    state = json.loads(Path(result["state_path"]).read_text(encoding="utf-8"))
    assert state["analysis_artifact"] == {}
    assert state["contributions"] == []


def test_depth_iteration_runner_blocks_sparse_debate_without_completion(tmp_path: Path) -> None:
    def sparse_debate_runner(
        *,
        agent_id: str,
        task: str,
        evidence_pack: dict[str, Any],
        output_contract: dict[str, Any],
        artifact_dir: Path,
        run_id: str,
        mode: str,
        fallback: dict[str, Any],
        timeout: float,
    ) -> dict[str, Any]:
        if agent_id == "neutral_frontier_researcher_baseline":
            return {
                "answer_markdown": " ".join(["neutral mechanism hypothesis experiment evidence"] * 120),
                "key_claims": [{"claim": f"claim {i}", "evidence_ids": ["chunk_0"]} for i in range(5)],
                "research_hypotheses": [{"hypothesis": f"h{i}"} for i in range(3)],
                "experiment_ideas": [{"title": f"e{i}"} for i in range(2)],
                "missing_evidence": ["negative results"],
                "source_urls": ["https://example.com/a", "https://example.com/b"],
                "uncertainty": "medium",
                "_ai": {"status": "pass", "provider": "fake", "model": "fake-high"},
            }
        if agent_id == "expert_lens_worker":
            lens_id = evidence_pack["lens_packet"]["lens_id"]
            marker = {
                "minimal_builder_systems_lens": "builder alpha implementation trace",
                "world_model_causal_lens": "causal beta predictive transition",
                "representation_ablation_lens": "ablation gamma benchmark probe",
            }[lens_id]
            payload = _strong_lens_output(evidence_pack, marker)
            payload["_ai"] = {"status": "pass", "provider": "fake", "model": "fake-high"}
            return payload
        return {
            "consensus": [],
            "disagreement": [],
            "blind_spots": [],
            "combined_experiments": [],
            "operator_contribution_matrix": [],
            "winning_lens_contributions": [],
            "rejected_lens_claims": [],
            "next_exploration_tasks": [],
            "critic_score": 0,
            "_ai": {"status": "pass", "provider": "fake", "model": "fake-xhigh"},
        }

    result = run_expert_lens_depth_iteration(
        signal_context={
            "title": "Sparse critic signal",
            "summary": "A signal where the critic returns sparse structure despite successful execution.",
            "topics": ["build", "world", "ablation", "eval"],
            "source_url": "https://example.com/signal",
        },
        profiles=_profiles(),
        expert_corpus_documents=_strong_corpus(),
        source_document_chunks=_strong_chunks(),
        idea_signatures=[
            {"lens_id": "minimal_builder_systems_lens"},
            {"lens_id": "world_model_causal_lens"},
            {"lens_id": "representation_ablation_lens"},
        ],
        loop_history=[
            {"status": "completed", "completed_tasks": ["a", "b"], "new_evidence_ids": ["ev1", "ev2"], "score_delta": 1.0},
            {"status": "completed", "completed_tasks": ["c", "d"], "new_evidence_ids": ["ev3", "ev4"], "score_delta": 1.0},
            {"status": "completed", "completed_tasks": ["e", "f"], "new_evidence_ids": ["ev5", "ev6"], "score_delta": 1.0},
        ],
        artifact_dir=tmp_path,
        run_id="sparse_debate_runner_test",
        ai_runner=sparse_debate_runner,
        integrity_key=TASK11_KEY,
        iteration_id="iter_sparse_debate",
    )

    assert result["status"] == "fail"
    assert result["blocked_reason"] == "operator_debate_validation_failed"
    state = json.loads(Path(result["state_path"]).read_text(encoding="utf-8"))
    assert state["debate_output"]["combined_experiments"] == []
    assert state["analysis_artifact"] == {}
    assert len(state["contributions"]) == 3
    assert state["execution_trace"][-1]["status"] == "pass"


def test_depth_loop_passes_one_deadline_and_bounded_remaining_budget_to_executor(
    tmp_path: Path,
    monkeypatch,
) -> None:
    now = [100.0]
    iteration_timeouts: list[float] = []
    iteration_require_explicit_topic_id: list[bool] = []
    executor_payloads: list[dict[str, Any]] = []
    monkeypatch.setattr(
        depth_runner,
        "time",
        SimpleNamespace(monotonic=lambda: now[0]),
        raising=False,
    )

    def fake_iteration(**payload: Any) -> dict[str, Any]:
        iteration_timeouts.append(payload["timeout"])
        iteration_require_explicit_topic_id.append(
            payload["require_explicit_topic_id"]
        )
        now[0] = 103.0
        return {
            "status": "fail",
            "iteration_id": payload["iteration_id"],
            "overall_score": 0.0,
            "average_score": 0.0,
            "state_path": str(tmp_path / "missing-state.json"),
            "evaluation_path": str(tmp_path / "evaluation.json"),
            "evaluation": {
                "status": "fail",
                "overall_score": 0.0,
                "average_score": 0.0,
                "dimensions": [],
                "next_loop_tasks": [],
            },
        }

    def improvement_executor(**payload: Any) -> dict[str, Any]:
        executor_payloads.append(payload)
        return {"status": "blocked"}

    monkeypatch.setattr(depth_runner, "run_expert_lens_depth_iteration", fake_iteration)

    run_expert_lens_depth_loop(
        signal_context={"topic_id": "topic_agent_systems"},
        expert_corpus_documents=[],
        source_document_chunks=[],
        idea_signatures=[],
        artifact_dir=tmp_path,
        run_id="deadline_budget_test",
        timeout=10.0,
        max_iterations=2,
        integrity_key=TASK11_KEY,
        require_explicit_topic_id=True,
        improvement_executor=improvement_executor,
    )

    assert iteration_timeouts == [10.0]
    assert iteration_require_explicit_topic_id == [True]
    assert len(executor_payloads) == 1
    assert executor_payloads[0]["deadline_monotonic"] == 110.0
    assert executor_payloads[0]["remaining_wall_seconds"] == 7.0


def test_depth_loop_does_not_call_executor_after_overall_deadline(
    tmp_path: Path,
    monkeypatch,
) -> None:
    now = [200.0]
    executor_calls: list[dict[str, Any]] = []
    monkeypatch.setattr(
        depth_runner,
        "time",
        SimpleNamespace(monotonic=lambda: now[0]),
        raising=False,
    )

    def fake_iteration(**payload: Any) -> dict[str, Any]:
        now[0] = 205.0
        return {
            "status": "fail",
            "iteration_id": payload["iteration_id"],
            "overall_score": 0.0,
            "average_score": 0.0,
            "state_path": str(tmp_path / "missing-state.json"),
            "evaluation_path": str(tmp_path / "evaluation.json"),
            "evaluation": {
                "status": "fail",
                "overall_score": 0.0,
                "average_score": 0.0,
                "dimensions": [],
                "next_loop_tasks": [],
            },
        }

    monkeypatch.setattr(depth_runner, "run_expert_lens_depth_iteration", fake_iteration)

    result = run_expert_lens_depth_loop(
        signal_context={"topic_id": "topic_agent_systems"},
        expert_corpus_documents=[],
        source_document_chunks=[],
        idea_signatures=[],
        artifact_dir=tmp_path,
        run_id="expired_deadline_test",
        timeout=5.0,
        max_iterations=2,
        integrity_key=TASK11_KEY,
        improvement_executor=lambda **payload: executor_calls.append(payload) or {},
    )

    assert executor_calls == []
    assert result["improvement_status"] == "deadline_exhausted"


def test_depth_loop_runner_does_not_repeat_static_inputs_without_improvement_executor(tmp_path: Path) -> None:
    def fake_ai_runner(
        *,
        agent_id: str,
        task: str,
        evidence_pack: dict[str, Any],
        output_contract: dict[str, Any],
        artifact_dir: Path,
        run_id: str,
        mode: str,
        fallback: dict[str, Any],
        timeout: float,
    ) -> dict[str, Any]:
        if agent_id == "neutral_frontier_researcher_baseline":
            return {
                "answer_markdown": " ".join(["neutral mechanism hypothesis experiment evidence"] * 120),
                "key_claims": [{"claim": f"claim {i}", "evidence_ids": ["chunk_0"]} for i in range(5)],
                "research_hypotheses": [{"hypothesis": f"h{i}"} for i in range(3)],
                "experiment_ideas": [{"title": f"e{i}"} for i in range(2)],
                "missing_evidence": ["negative results"],
                "source_urls": ["https://example.com/a", "https://example.com/b"],
                "uncertainty": "medium",
                "_ai": {"status": "pass", "provider": "fake", "model": "fake-high"},
            }
        if agent_id == "expert_lens_worker":
            lens_id = evidence_pack["lens_packet"]["lens_id"]
            marker = {
                "minimal_builder_systems_lens": "tiny runnable notebook visible trace implementation",
                "world_model_causal_lens": "predictive state causal planning transition model",
                "representation_ablation_lens": "bottleneck probe benchmark metric ablation",
            }[lens_id]
            payload = _strong_lens_output(evidence_pack, marker)
            payload["_ai"] = {"status": "pass", "provider": "fake", "model": "fake-high"}
            return payload
        debate = _strong_debate(evidence_pack)
        debate["_ai"] = {"status": "pass", "provider": "fake", "model": "fake-xhigh"}
        return debate

    result = run_expert_lens_depth_loop(
        signal_context={
            "title": "Loop closure signal",
            "summary": "A signal about expert-lens loop closure.",
            "topics": ["build", "world", "ablation", "eval"],
            "source_url": "https://example.com/signal",
        },
        profiles=_profiles(),
        expert_corpus_documents=_strong_corpus(),
        source_document_chunks=_strong_chunks(),
        idea_signatures=[
            {"lens_id": "minimal_builder_systems_lens"},
            {"lens_id": "world_model_causal_lens"},
            {"lens_id": "representation_ablation_lens"},
        ],
        artifact_dir=tmp_path,
        run_id="loop_runner_test",
        ai_runner=fake_ai_runner,
        integrity_key=TASK11_KEY,
        max_iterations=4,
        iteration_prefix="loop_test",
    )

    assert result["status"] == "fail"
    assert result["loop_history"] == []
    assert result["iteration_id"] == "loop_test_01"
    assert Path(result["state_path"]).exists()


def test_depth_loop_resume_retries_a_definitive_model_unavailable_result(tmp_path: Path) -> None:
    first_calls: list[str] = []

    def unavailable_ai_runner(**kwargs: Any) -> dict[str, Any]:
        first_calls.append(str(kwargs["agent_id"]))
        return {
            **kwargs["fallback"],
            "_ai": {"status": "fallback", "provider": "fake-unavailable"},
        }

    common = {
        "signal_context": {
            "title": "Recoverable provider outage",
            "summary": "A governed expert-lens run should resume after a definitive provider outage.",
            "topics": ["build", "world", "ablation", "eval"],
            "source_url": "https://example.com/signal",
        },
        "profiles": _profiles(),
        "expert_corpus_documents": _strong_corpus(),
        "source_document_chunks": _strong_chunks(),
        "idea_signatures": [
            {"lens_id": "minimal_builder_systems_lens"},
            {"lens_id": "world_model_causal_lens"},
            {"lens_id": "representation_ablation_lens"},
        ],
        "artifact_dir": tmp_path,
        "run_id": "recoverable_provider_resume",
        "integrity_key": TASK11_KEY,
        "max_iterations": 1,
        "iteration_prefix": "recoverable_provider",
        "initial_loop_history": _validated_loop_history(),
    }
    first = run_expert_lens_depth_loop(ai_runner=unavailable_ai_runner, **common)

    first_state = json.loads(Path(first["state_path"]).read_text(encoding="utf-8"))
    assert first_state["blocked_reason"] == "neutral_baseline_not_validated"
    assert first_calls == ["neutral_frontier_researcher_baseline"]

    resumed_calls: list[str] = []

    def recovered_ai_runner(**kwargs: Any) -> dict[str, Any]:
        agent_id = str(kwargs["agent_id"])
        evidence_pack = kwargs["evidence_pack"]
        resumed_calls.append(agent_id)
        if agent_id == "neutral_frontier_researcher_baseline":
            return {
                "answer_markdown": " ".join(["neutral mechanism hypothesis experiment evidence"] * 120),
                "key_claims": [{"claim": f"claim {i}", "evidence_ids": ["chunk_0"]} for i in range(5)],
                "research_hypotheses": [{"hypothesis": f"h{i}"} for i in range(3)],
                "experiment_ideas": [{"title": f"e{i}"} for i in range(2)],
                "missing_evidence": ["negative results"],
                "source_urls": ["https://example.com/a", "https://example.com/b"],
                "uncertainty": "medium",
                "_ai": {"status": "pass", "provider": "fake", "model": "fake-high"},
            }
        if agent_id == "expert_lens_worker":
            lens_id = evidence_pack["lens_packet"]["lens_id"]
            marker = {
                "minimal_builder_systems_lens": "tiny runnable notebook visible trace implementation",
                "world_model_causal_lens": "predictive state causal planning transition model",
                "representation_ablation_lens": "bottleneck probe benchmark metric ablation",
            }[lens_id]
            payload = _strong_lens_output(evidence_pack, marker)
            payload["_ai"] = {"status": "pass", "provider": "fake", "model": "fake-high"}
            return payload
        debate = _strong_debate(evidence_pack)
        debate["_ai"] = {"status": "pass", "provider": "fake", "model": "fake-xhigh"}
        return debate

    resumed = run_expert_lens_depth_loop(ai_runner=recovered_ai_runner, **common)

    assert resumed["status"] == "fail"
    assert resumed["iteration_id"] != first["iteration_id"]
    assert resumed_calls[0] == "neutral_frontier_researcher_baseline"
    completed_call_count = len(resumed_calls)

    replayed = run_expert_lens_depth_loop(ai_runner=recovered_ai_runner, **common)

    assert replayed["status"] == "fail"
    assert len(resumed_calls) == completed_call_count


def test_governed_stage_attempt_never_retries_an_unknown_external_outcome(tmp_path: Path) -> None:
    logical_stage_dir = tmp_path / "governance" / "stage_unknown"
    checkpoint_path = logical_stage_dir / "orchestrator" / "orchestration-checkpoint.json"
    checkpoint_path.parent.mkdir(parents=True)
    checkpoint = {
        "run_status": "blocked_unknown_external_outcome",
        "task_states": {"task_unknown": "blocked_unknown_external_outcome"},
        "cumulative_model_cost_usd": 0.05,
    }
    checkpoint["checkpoint_hmac_sha256"] = _state_binding_hmac(TASK11_KEY, checkpoint)
    checkpoint_path.write_text(json.dumps(checkpoint), encoding="utf-8")

    selection = _select_governed_stage_attempt(
        logical_stage_dir=logical_stage_dir,
        integrity_key=TASK11_KEY,
        max_recovery_attempts=2,
    )

    assert selection["attempt_id"] == "initial"
    assert selection["status"] == "blocked_unknown_external_outcome"
    assert selection["created"] is False
    assert not (logical_stage_dir / "attempts").exists()


def test_depth_loop_runner_does_not_close_when_new_corpus_evidence_is_not_cited(
    tmp_path: Path,
) -> None:
    calls: list[dict[str, Any]] = []

    def fake_ai_runner(
        *,
        agent_id: str,
        task: str,
        evidence_pack: dict[str, Any],
        output_contract: dict[str, Any],
        artifact_dir: Path,
        run_id: str,
        mode: str,
        fallback: dict[str, Any],
        timeout: float,
    ) -> dict[str, Any]:
        calls.append({"agent_id": agent_id, "run_id": run_id})
        if agent_id == "neutral_frontier_researcher_baseline":
            return {
                "answer_markdown": " ".join(["neutral mechanism hypothesis experiment evidence"] * 120),
                "key_claims": [{"claim": f"claim {i}", "evidence_ids": ["chunk_0"]} for i in range(5)],
                "research_hypotheses": [{"hypothesis": f"h{i}"} for i in range(3)],
                "experiment_ideas": [{"title": f"e{i}"} for i in range(2)],
                "missing_evidence": ["negative results"],
                "source_urls": ["https://example.com/a", "https://example.com/b"],
                "uncertainty": "medium",
                "_ai": {"status": "pass", "provider": "fake", "model": "fake-high"},
            }
        if agent_id == "expert_lens_worker":
            lens_id = evidence_pack["lens_packet"]["lens_id"]
            marker = {
                "minimal_builder_systems_lens": "tiny runnable notebook visible trace implementation",
                "world_model_causal_lens": "predictive state causal planning transition model",
                "representation_ablation_lens": "bottleneck probe benchmark metric ablation",
            }[lens_id]
            payload = _strong_lens_output(evidence_pack, marker)
            payload["_ai"] = {"status": "pass", "provider": "fake", "model": "fake-high"}
            return payload
        debate = _strong_debate(evidence_pack)
        debate["_ai"] = {"status": "pass", "provider": "fake", "model": "fake-xhigh"}
        return debate

    initial_corpus = [
        document
        for document in _strong_corpus()
        if not (
            document["lens_id"] == "minimal_builder_systems_lens"
            and document["document_type"] == "paper"
        )
    ]
    executor_calls: list[dict[str, Any]] = []

    def improvement_executor(**payload: Any) -> dict[str, Any]:
        executor_calls.append(payload)
        documents = [*payload["expert_corpus_documents"]]
        new_ids = ["expert_pub_doc_a", "expert_pub_doc_b"]
        for index, document_id in enumerate(new_ids):
            documents.append(
                {
                    "id": document_id,
                    "document_id": document_id,
                    "lens_id": "minimal_builder_systems_lens",
                    "document_type": "publication",
                    "trust_tier": "primary",
                    "source_url": f"https://arxiv.org/abs/1412.230{index + 6}",
                    "title": f"Verified Karpathy paper {index}",
                    "text": (
                        "Verified paper method evidence with a controlled evaluation, "
                        f"falsifier, and distinct mechanism {index}."
                    ),
                    "evidence_id": document_id,
                    "corpus_role": "verified_public_work",
                    "method_evidence_eligible": True,
                    "primary_source": True,
                    "method_signal": f"controlled method mechanism {index}",
                    "negative_evidence": index == 1,
                    "confidence": 0.9,
                }
            )
        evidence_bundle = write_improvement_evidence_bundle(
            artifact_dir=Path(payload["artifact_dir"]),
            task_id="depth_loop_expert_corpus_coverage",
            new_evidence_ids=new_ids,
            expert_corpus_documents=documents,
            source_document_chunks=payload["source_document_chunks"],
        )
        assert evidence_bundle is not None
        return {
            "status": "completed",
            "completed_task_ids": ["depth_loop_expert_corpus_coverage"],
            "new_evidence_ids": new_ids,
            "receipts": [
                {
                    "receipt_id": "receipt_corpus_hydration",
                    "task_id": "depth_loop_expert_corpus_coverage",
                    "status": "validated",
                    "evidence_ids": new_ids,
                    **evidence_bundle,
                }
            ],
            "expert_corpus_documents": documents,
            "source_document_chunks": payload["source_document_chunks"],
            "idea_signatures": payload["idea_signatures"],
        }

    result = run_expert_lens_depth_loop(
        signal_context={
            "title": "Receipt-backed loop closure signal",
            "summary": "A signal that requires real expert-corpus evidence before reevaluation.",
            "topics": ["build", "world", "ablation", "eval"],
            "source_url": "https://example.com/signal",
        },
        profiles=_profiles(),
        expert_corpus_documents=initial_corpus,
        source_document_chunks=_strong_chunks(),
        idea_signatures=[
            {"lens_id": "minimal_builder_systems_lens"},
            {"lens_id": "world_model_causal_lens"},
            {"lens_id": "representation_ablation_lens"},
        ],
        artifact_dir=tmp_path,
        run_id="receipt_loop_runner_test",
        ai_runner=fake_ai_runner,
        improvement_executor=improvement_executor,
        integrity_key=TASK11_KEY,
        max_iterations=3,
        iteration_prefix="receipt_loop_test",
    )

    assert result["status"] == "fail"
    assert len(executor_calls) == 2
    assert len(result["loop_history"]) == 1
    history = result["loop_history"][0]
    assert history["completed_tasks"] == ["depth_loop_expert_corpus_coverage"]
    assert history["new_evidence_ids"] == ["expert_pub_doc_a", "expert_pub_doc_b"]
    assert history["receipts"][0]["status"] == "validated"
    assert history["score_delta"] > 0
    assert history["reanalyzed_evidence_ids"] == []
    assert history["reanalyzed_with_new_evidence"] is False
    assert any(call["run_id"].endswith("_02") for call in calls)


def test_depth_loop_runner_closes_when_saturated_quality_reanalyzes_new_evidence(
    tmp_path: Path,
) -> None:
    calls: list[dict[str, Any]] = []

    def fake_ai_runner(**kwargs: Any) -> dict[str, Any]:
        agent_id = kwargs["agent_id"]
        evidence_pack = kwargs["evidence_pack"]
        calls.append({"agent_id": agent_id, "run_id": kwargs["run_id"]})
        if agent_id == "neutral_frontier_researcher_baseline":
            source_chunk_ids = {
                str(item.get("chunk_id") or "")
                for item in evidence_pack.get("source_document_chunks") or []
                if isinstance(item, dict)
            }
            primary_evidence_id = (
                "new_domain_source_chunk"
                if "new_domain_source_chunk" in source_chunk_ids
                else "chunk_0"
            )
            return {
                "answer_markdown": " ".join(["neutral mechanism hypothesis experiment evidence"] * 120),
                "key_claims": [
                    {
                        "claim": f"claim {i}",
                        "evidence_ids": [primary_evidence_id if i == 0 else "chunk_0"],
                    }
                    for i in range(5)
                ],
                "research_hypotheses": [{"hypothesis": f"h{i}"} for i in range(3)],
                "experiment_ideas": [{"title": f"e{i}"} for i in range(2)],
                "missing_evidence": ["negative results"],
                "source_urls": ["https://example.com/a", "https://example.com/b"],
                "uncertainty": "medium",
                "_ai": {"status": "pass", "provider": "fake", "model": "fake-high"},
            }
        if agent_id == "expert_lens_worker":
            lens_id = evidence_pack["lens_packet"]["lens_id"]
            marker = {
                "minimal_builder_systems_lens": "tiny runnable notebook visible trace implementation",
                "world_model_causal_lens": "predictive state causal planning transition model",
                "representation_ablation_lens": "bottleneck probe benchmark metric ablation",
            }[lens_id]
            payload = _strong_lens_output(evidence_pack, marker)
            payload["_ai"] = {"status": "pass", "provider": "fake", "model": "fake-high"}
            return payload
        debate = _strong_debate(evidence_pack)
        debate["_ai"] = {"status": "pass", "provider": "fake", "model": "fake-xhigh"}
        return debate

    def improvement_executor(**payload: Any) -> dict[str, Any]:
        new_chunk_id = "new_domain_source_chunk"
        chunks = [
            *payload["source_document_chunks"],
            {
                "chunk_id": new_chunk_id,
                "document_id": "new_domain_source_document",
                "evidence_id": new_chunk_id,
                "source_url": "https://example.com/new-domain-source",
                "title": "New domain evidence",
                "text": _rich_text("new domain mechanism falsifier trajectory", 12),
            },
        ]
        causal_binding = {
            "topic_id": payload["signal_context"]["topic_id"],
            "dossier_id": payload["signal_context"]["dossier_id"],
            "dossier_snapshot_sha256": payload["signal_context"][
                "dossier_snapshot_sha256"
            ],
            "origin_run_id": f"{payload['run_id']}:synthetic-closure",
            "parent_run_id": payload["run_id"],
            "iteration_id": payload["iteration_id"],
            "iteration_state_binding_sha256": "e" * 64,
            "exploration_task_ids": ["task_new_domain_source"],
            "investigation_receipt_ids": ["investigation_new_domain_source"],
            "normalized_event_ids_by_task": {
                "task_new_domain_source": ["event_new_domain_source"]
            },
        }
        evidence_bundle = write_improvement_evidence_bundle(
            artifact_dir=Path(payload["artifact_dir"]),
            task_id="depth_loop_loop_closure",
            new_evidence_ids=[new_chunk_id],
            expert_corpus_documents=payload["expert_corpus_documents"],
            source_document_chunks=chunks,
            causal_binding=causal_binding,
        )
        assert evidence_bundle is not None
        return {
            "status": "completed",
            "completed_task_ids": ["depth_loop_loop_closure"],
            "new_evidence_ids": [new_chunk_id],
            "receipts": [
                {
                    "receipt_id": "receipt_new_domain_source_chunk",
                    "task_id": "depth_loop_loop_closure",
                    "status": "validated",
                    "evidence_ids": [new_chunk_id],
                    "investigation_receipt_ids": [
                        "investigation_new_domain_source"
                    ],
                    "causal_binding": causal_binding,
                    **evidence_bundle,
                }
            ],
            "expert_corpus_documents": payload["expert_corpus_documents"],
            "source_document_chunks": chunks,
            "idea_signatures": payload["idea_signatures"],
            "metadata": {"causal_binding": causal_binding},
        }

    result = run_expert_lens_depth_loop(
        signal_context={
            "topic_id": "topic_agent_systems",
            "dossier_id": "dossier_agent_systems",
            "dossier_snapshot_sha256": "d" * 64,
            "title": "Saturated evidence-backed loop closure",
            "summary": "A strong run must admit and reanalyze one new domain source.",
            "topics": ["build", "world", "ablation", "eval"],
            "source_url": "https://example.com/signal",
        },
        profiles=_profiles(),
        expert_corpus_documents=_strong_corpus(),
        source_document_chunks=_strong_chunks(),
        idea_signatures=[
            {"lens_id": "minimal_builder_systems_lens"},
            {"lens_id": "world_model_causal_lens"},
            {"lens_id": "representation_ablation_lens"},
        ],
        artifact_dir=tmp_path,
        run_id="saturated_loop_runner_test",
        ai_runner=fake_ai_runner,
        improvement_executor=improvement_executor,
        integrity_key=TASK11_KEY,
        max_iterations=3,
        iteration_prefix="saturated_loop_test",
    )

    assert result["status"] == "pass"
    assert len(result["loop_history"]) == 1
    history = result["loop_history"][0]
    assert history["score_delta"] == 0.0
    assert history["non_loop_score_delta"] == 0.0
    assert history["quality_preserved_at_target"] is True
    assert history["reanalyzed_evidence_ids"] == ["new_domain_source_chunk"]
    assert history["reanalyzed_with_new_evidence"] is True
    attestation = history["closure_attestation"]
    state = json.loads(Path(result["state_path"]).read_text(encoding="utf-8"))
    assert attestation["schema_version"] == 2
    assert attestation["state_binding"] == state["state_binding"]
    assert attestation["observed_state_projection_sha256"] == (
        _depth_state_projection_sha256(state)
    )
    assert attestation["observed_non_loop_evaluation_sha256"] == (
        _depth_non_loop_evaluation_sha256(result["evaluation"])
    )
    assert any(call["run_id"].endswith("_02") for call in calls)


def test_depth_loop_runner_stops_when_executor_returns_no_new_evidence(tmp_path: Path) -> None:
    def fake_ai_runner(**kwargs: Any) -> dict[str, Any]:
        agent_id = kwargs["agent_id"]
        evidence_pack = kwargs["evidence_pack"]
        if agent_id == "neutral_frontier_researcher_baseline":
            return {
                "answer_markdown": " ".join(["neutral mechanism hypothesis experiment evidence"] * 120),
                "key_claims": list(range(5)),
                "research_hypotheses": list(range(3)),
                "experiment_ideas": list(range(2)),
                "missing_evidence": ["negative results"],
                "source_urls": ["https://example.com/a", "https://example.com/b"],
                "uncertainty": "medium",
                "_ai": {"status": "pass", "provider": "fake", "model": "fake-high"},
            }
        if agent_id == "expert_lens_worker":
            payload = _strong_lens_output(evidence_pack, evidence_pack["lens_packet"]["lens_id"])
            payload["_ai"] = {"status": "pass", "provider": "fake", "model": "fake-high"}
            return payload
        debate = _strong_debate(evidence_pack)
        debate["_ai"] = {"status": "pass", "provider": "fake", "model": "fake-xhigh"}
        return debate

    result = run_expert_lens_depth_loop(
        signal_context={"title": "No-op repair", "summary": "No evidence changes.", "topics": ["build", "world", "ablation"], "source_url": "https://example.com/signal"},
        profiles=_profiles(),
        expert_corpus_documents=_strong_corpus(),
        source_document_chunks=_strong_chunks(),
        idea_signatures=[
            {"lens_id": "minimal_builder_systems_lens"},
            {"lens_id": "world_model_causal_lens"},
            {"lens_id": "representation_ablation_lens"},
        ],
        artifact_dir=tmp_path,
        run_id="noop_loop_runner_test",
        ai_runner=fake_ai_runner,
        improvement_executor=lambda **payload: {
            "status": "completed",
            "completed_task_ids": ["depth_loop_loop_closure"],
            "new_evidence_ids": [],
            "receipts": [],
            "expert_corpus_documents": payload["expert_corpus_documents"],
            "source_document_chunks": payload["source_document_chunks"],
            "idea_signatures": payload["idea_signatures"],
        },
        integrity_key=TASK11_KEY,
        max_iterations=4,
        iteration_prefix="noop_loop_test",
    )

    assert result["status"] == "fail"
    assert result["loop_history"] == []
    assert result["iteration_id"] == "noop_loop_test_01"


def test_depth_loop_runner_reuses_validated_prior_history_without_replaying_repair(tmp_path: Path) -> None:
    def fake_ai_runner(
        *,
        agent_id: str,
        task: str,
        evidence_pack: dict[str, Any],
        output_contract: dict[str, Any],
        artifact_dir: Path,
        run_id: str,
        mode: str,
        fallback: dict[str, Any],
        timeout: float,
    ) -> dict[str, Any]:
        if run_id.endswith("_04") and agent_id == "expert_lens_worker":
            return {**fallback, "_ai": {"status": "fallback", "provider": "fake"}}
        if agent_id == "neutral_frontier_researcher_baseline":
            return {
                "answer_markdown": " ".join(["neutral mechanism hypothesis experiment evidence"] * 120),
                "key_claims": [{"claim": f"claim {i}", "evidence_ids": ["chunk_0"]} for i in range(5)],
                "research_hypotheses": [{"hypothesis": f"h{i}"} for i in range(3)],
                "experiment_ideas": [{"title": f"e{i}"} for i in range(2)],
                "missing_evidence": ["negative results"],
                "source_urls": ["https://example.com/a", "https://example.com/b"],
                "uncertainty": "medium",
                "_ai": {"status": "pass", "provider": "fake", "model": "fake-high"},
            }
        if agent_id == "expert_lens_worker":
            lens_id = evidence_pack["lens_packet"]["lens_id"]
            marker = {
                "minimal_builder_systems_lens": "tiny runnable notebook visible trace implementation",
                "world_model_causal_lens": "predictive state causal planning transition model",
                "representation_ablation_lens": "bottleneck probe benchmark metric ablation",
            }[lens_id]
            payload = _strong_lens_output(evidence_pack, marker)
            payload["_ai"] = {"status": "pass", "provider": "fake", "model": "fake-high"}
            return payload
        debate = _strong_debate(evidence_pack)
        debate["_ai"] = {"status": "pass", "provider": "fake", "model": "fake-xhigh"}
        return debate

    result = run_expert_lens_depth_loop(
        signal_context={"title": "Best artifact signal", "summary": "best artifact should survive", "topics": ["build", "world", "ablation"], "source_url": "https://example.com/signal"},
        profiles=_profiles(),
        expert_corpus_documents=_strong_corpus(),
        source_document_chunks=_strong_chunks(),
        idea_signatures=[
            {"lens_id": "minimal_builder_systems_lens"},
            {"lens_id": "world_model_causal_lens"},
            {"lens_id": "representation_ablation_lens"},
        ],
        artifact_dir=tmp_path,
        run_id="loop_regression_test",
        ai_runner=fake_ai_runner,
        initial_loop_history=_validated_loop_history(),
        integrity_key=TASK11_KEY,
        max_iterations=4,
        iteration_prefix="loop_regression",
    )

    assert result["status"] == "fail"
    assert result["loop_history"] == _validated_loop_history()
