from __future__ import annotations

from collections import defaultdict
import hashlib
from pathlib import Path

import pytest

from getinfo.investigation.evidence_gain import (
    EvidenceClaim,
    EvidenceContradiction,
    EvidenceSet,
    canonical_source_identity,
)
from getinfo.investigation.loop import (
    GovernedStageReceipt,
    InvestigationContract,
    InvestigationLoop,
    InvestigationRoundOutcome,
    InvestigationSynthesisOutcome,
)


def _source(url: str, evidence_id: str, family: str = "official"):
    return canonical_source_identity(
        {
            "url": url,
            "source_type": family,
            "provider": family,
            "evidence_id": evidence_id,
            "raw": {
                "identity_verification": {
                    "authority": "operator_verified",
                    "verified": True,
                    "source_family": family,
                    "source_family_verified": True,
                }
            },
        }
    )


def _context_anchor(evidence_ids: tuple[str, ...]) -> str:
    return hashlib.sha256("\0".join(sorted(evidence_ids)).encode("utf-8")).hexdigest()


def _set(
    *sources,
    claims: tuple[EvidenceClaim, ...] = (),
    contradictions: tuple[EvidenceContradiction, ...] = (),
    gaps: tuple[str, ...] = (),
    anchor: str = "initial",
) -> EvidenceSet:
    evidence_ids = tuple(
        evidence_id for source in sources for evidence_id in source.evidence_ids
    )
    return EvidenceSet(
        sources=tuple(sources),
        claims=claims,
        contradictions=contradictions,
        critical_gaps=gaps,
        blackboard_anchor=f"bb_{anchor}",
        context_anchor=_context_anchor(evidence_ids),
    )


def _receipt(
    receipt_id: str,
    *,
    stage: str = "critic",
    status: str = "completed",
    fallback_used: bool = False,
    error_type: str | None = None,
    evidence_ids: tuple[str, ...] = ("ev_seed",),
) -> GovernedStageReceipt:
    return GovernedStageReceipt(
        receipt_id=receipt_id,
        stage=stage,
        status=status,
        provider="fixture",
        model="fixture-high",
        external_call_ids=(f"call_{receipt_id}",),
        evidence_ids=evidence_ids,
        cost_usd=0.1 if status == "completed" else 0.0,
        fallback_used=fallback_used,
        error_type=error_type,
        context_receipt_sha256=_context_anchor(evidence_ids),
    )


class FakeBackend:
    def __init__(
        self,
        rounds: list[InvestigationRoundOutcome],
        synthesis: InvestigationSynthesisOutcome | None = None,
    ) -> None:
        self.rounds = list(rounds)
        self.synthesis = synthesis
        self._round_cache: dict[str, InvestigationRoundOutcome] = {}
        self._synthesis_cache: dict[str, InvestigationSynthesisOutcome] = {}
        self.external_calls = defaultdict(int)

    def investigate_round(self, **kwargs):
        round_id = kwargs["round_id"]
        if round_id in self._round_cache:
            return self._round_cache[round_id]
        self.external_calls[round_id] += 1
        outcome = self.rounds.pop(0)
        self._round_cache[round_id] = outcome
        return outcome

    def synthesize(self, **kwargs):
        synthesis_id = kwargs["synthesis_id"]
        if synthesis_id in self._synthesis_cache:
            return self._synthesis_cache[synthesis_id]
        self.external_calls[synthesis_id] += 1
        if self.synthesis is None:
            raise AssertionError("synthesis was not expected")
        self._synthesis_cache[synthesis_id] = self.synthesis
        return self.synthesis


def _contract(**updates) -> InvestigationContract:
    values = {
        "contract_id": "golden_research",
        "dossier_id": "dossier_1",
        "objective": "Investigate the claim with independent evidence.",
        "initial_questions": ("What independent evidence resolves the central claim?",),
        "minimum_independent_sources": 3,
        "zero_gain_patience": 2,
        "max_rounds_budget": 4,
        "max_wall_seconds": 120.0,
        "max_cost_usd": 10.0,
    }
    values.update(updates)
    return InvestigationContract(**values)


def test_single_seed_all_ai_503_cannot_complete(tmp_path: Path) -> None:
    seed = _source("https://example.org/seed", "ev_seed")
    initial = _set(seed, gaps=("missing_independent_sources",))
    backend = FakeBackend(
        [
            InvestigationRoundOutcome(
                status="blocked_model_unavailable",
                evidence=initial,
                critic_receipt=_receipt(
                    "critic_503",
                    status="blocked",
                    error_type="http_503",
                ),
                next_questions=(),
                converged=False,
                tool_receipts=(),
                model_receipts=(),
                child_task_ids=(),
                cost_usd=0.0,
                wall_seconds=0.2,
            )
        ]
    )

    receipt = InvestigationLoop(backend=backend, state_dir=tmp_path).run(
        "dossier_1", _contract(), initial_evidence=initial
    )

    assert receipt.status == "blocked_model_unavailable"
    assert receipt.independent_source_count == 1
    assert receipt.cumulative_evidence_gain.scalar == 0
    assert receipt.completed_task_count == 0
    assert receipt.stop_reason == "critic_or_model_unavailable"


def test_repeated_results_hit_zero_gain_patience_and_block_missing_evidence(tmp_path: Path) -> None:
    seed = _source("https://example.org/seed", "ev_seed")
    initial = _set(seed, gaps=("missing_independent_sources",))
    repeated = InvestigationRoundOutcome(
        status="completed",
        evidence=initial,
        critic_receipt=_receipt("critic_pass"),
        next_questions=("Find another independent source.",),
        converged=False,
        tool_receipts=(),
        model_receipts=(),
        child_task_ids=(),
        cost_usd=0.1,
        wall_seconds=0.2,
    )
    backend = FakeBackend([repeated, repeated])

    receipt = InvestigationLoop(backend=backend, state_dir=tmp_path).run(
        "dossier_1", _contract(zero_gain_patience=2), initial_evidence=initial
    )

    assert receipt.status == "blocked_missing_evidence"
    assert len(receipt.round_receipts) == 2
    assert all(item.evidence_gain.scalar == 0 for item in receipt.round_receipts)
    assert receipt.completed_task_count == 0


def test_gap_removal_without_new_evidence_cannot_reach_synthesis(tmp_path: Path) -> None:
    official = _source("https://lab.example.org/result", "ev_official", "official_blog")
    paper = _source("https://arxiv.org/abs/2606.12345", "ev_paper", "paper_index")
    code = _source("https://github.com/lab/result", "ev_code", "code_repository")
    initial = _set(official, paper, code, gaps=("missing_replication",))
    same_sources = _set(official, paper, code, gaps=(), anchor="model_gap_removal")
    backend = FakeBackend(
        [
            InvestigationRoundOutcome(
                status="completed",
                evidence=same_sources,
                critic_receipt=_receipt(
                    "critic_gap_only",
                    evidence_ids=("ev_official", "ev_paper", "ev_code"),
                ),
                next_questions=(),
                converged=True,
                tool_receipts=(),
                model_receipts=(),
                child_task_ids=(),
                cost_usd=0.1,
                wall_seconds=0.1,
            )
        ]
    )

    receipt = InvestigationLoop(backend=backend, state_dir=tmp_path).run(
        "dossier_1", _contract(max_rounds_budget=1), initial_evidence=initial
    )

    assert receipt.status == "blocked_missing_evidence"
    assert receipt.cumulative_evidence_gain.scalar == 0
    assert not any(key.startswith("synthesis_") for key in backend.external_calls)


def test_high_severity_contradiction_prevents_synthesis_and_completion(tmp_path: Path) -> None:
    seed = _source("https://example.org/seed", "ev_seed")
    counter = _source("https://independent.example.net/counter", "ev_counter", "paper")
    initial = _set(seed)
    contradiction = EvidenceContradiction(
        contradiction_id="contra_1",
        proposition="The independent replication rejects the original effect.",
        severity="high",
        evidence_ids=("ev_seed", "ev_counter"),
        resolved=False,
    )
    backend = FakeBackend(
        [
            InvestigationRoundOutcome(
                status="completed",
                evidence=_set(seed, counter, contradictions=(contradiction,), anchor="round_1"),
                critic_receipt=_receipt(
                    "critic_contradiction",
                    evidence_ids=("ev_seed", "ev_counter"),
                ),
                next_questions=(),
                converged=True,
                tool_receipts=(),
                model_receipts=(),
                child_task_ids=(),
                cost_usd=0.1,
                wall_seconds=0.2,
            )
        ]
    )

    receipt = InvestigationLoop(backend=backend, state_dir=tmp_path).run(
        "dossier_1", _contract(max_rounds_budget=1), initial_evidence=initial
    )

    assert receipt.status == "blocked_missing_evidence"
    assert receipt.cumulative_evidence_gain.new_contradiction_ids == ("contra_1",)
    assert "contradiction:contra_1" in receipt.unresolved_gaps
    assert not any(key.startswith("synthesis_") for key in backend.external_calls)


def test_completed_validated_requires_three_sources_gain_and_governed_synthesis(tmp_path: Path) -> None:
    seed = _source("https://example.org/seed", "ev_seed")
    paper = _source("https://arxiv.org/abs/2606.12345", "ev_paper", "paper")
    code = _source("https://github.com/lab/repo", "ev_code", "code_repository")
    initial = _set(seed, gaps=("missing_independent_sources",))
    claim = EvidenceClaim(
        claim_id="claim_supported",
        normalized_proposition="The method and implementation match the official description.",
        claim_type="fact",
        supporting_evidence_ids=("ev_seed", "ev_paper", "ev_code"),
        contradicting_evidence_ids=(),
        confidence=0.84,
        unresolved_gaps=(),
    )
    after = _set(seed, paper, code, claims=(claim,), gaps=(), anchor="round_1")
    backend = FakeBackend(
        [
            InvestigationRoundOutcome(
                status="completed",
                evidence=after,
                critic_receipt=_receipt(
                    "critic_success",
                    evidence_ids=("ev_seed", "ev_paper", "ev_code"),
                ),
                next_questions=(),
                converged=True,
                tool_receipts=(),
                model_receipts=(),
                child_task_ids=(),
                cost_usd=0.2,
                wall_seconds=0.5,
            )
        ],
        InvestigationSynthesisOutcome(
            status="completed",
            receipt=_receipt(
                "synthesis_success",
                stage="synthesis",
                evidence_ids=("ev_seed", "ev_paper", "ev_code"),
            ),
            final_claims=(claim,),
            unresolved_gaps=(),
            summary="A grounded synthesis across official, paper, and code evidence.",
            next_questions=(),
            child_task_ids=(),
        ),
    )

    receipt = InvestigationLoop(backend=backend, state_dir=tmp_path).run(
        "dossier_1", _contract(), initial_evidence=initial
    )

    assert receipt.status == "completed_validated"
    assert receipt.independent_source_count == 3
    assert receipt.cumulative_evidence_gain.scalar > 0
    assert receipt.completed_task_count == 1
    assert receipt.critic_receipt is not None and receipt.critic_receipt.successful
    assert receipt.synthesis_receipt is not None and receipt.synthesis_receipt.successful


def test_bounded_negative_finding_can_complete_only_as_audited_with_gaps(
    tmp_path: Path,
) -> None:
    official = _source("https://lab.example.org/results", "ev_official", "official")
    paper = _source("https://arxiv.org/abs/2606.12345", "ev_paper", "paper")
    code = _source(
        "https://github.com/lab/repo/releases",
        "ev_code",
        "code_repository",
    )
    gap = "missing_official_ablation_results"
    initial = _set(official, gaps=(gap,))
    bounded = EvidenceClaim(
        claim_id="claim_bounded_negative",
        normalized_proposition=(
            "No ablation result was found in the checked official results page, "
            "paper record, or repository release history as captured for this run."
        ),
        claim_type="bounded_negative_finding",
        supporting_evidence_ids=("ev_official", "ev_paper", "ev_code"),
        contradicting_evidence_ids=(),
        confidence=0.78,
        unresolved_gaps=(),
        bounded_scope="the three checked first-party sources captured for this run",
        checked_source_urls=(
            "https://lab.example.org/results",
            "https://arxiv.org/abs/2606.12345",
            "https://github.com/lab/repo/releases",
        ),
        bounded_gap_ids=(gap,),
        exhaustive_within_scope=True,
    )
    after = _set(
        official,
        paper,
        code,
        claims=(bounded,),
        gaps=(gap,),
        anchor="bounded_negative_round",
    )

    def run(allow: bool, state_dir: Path):
        backend = FakeBackend(
            [
                InvestigationRoundOutcome(
                    status="completed",
                    evidence=after,
                    critic_receipt=_receipt(
                        f"critic_bounded_{allow}",
                        evidence_ids=("ev_official", "ev_paper", "ev_code"),
                    ),
                    next_questions=(),
                    converged=True,
                    tool_receipts=(),
                    model_receipts=(),
                    child_task_ids=(),
                    cost_usd=0.1,
                    wall_seconds=0.1,
                )
            ],
            InvestigationSynthesisOutcome(
                status="completed",
                receipt=_receipt(
                    f"synthesis_bounded_{allow}",
                    stage="synthesis",
                    evidence_ids=("ev_official", "ev_paper", "ev_code"),
                ),
                final_claims=(bounded,),
                unresolved_gaps=(),
                summary="The negative finding is bounded to the checked sources.",
                next_questions=(),
                child_task_ids=(),
            ),
        )
        return InvestigationLoop(backend=backend, state_dir=state_dir).run(
            "dossier_1",
            _contract(allow_bounded_negative_findings=allow),
            initial_evidence=initial,
        )

    denied = run(False, tmp_path / "bounded_denied")
    allowed = run(True, tmp_path / "bounded_allowed")

    assert denied.status == "blocked_missing_evidence"
    assert allowed.status == "completed_with_gaps"
    assert allowed.unresolved_gaps == (gap,)
    assert allowed.completed_task_count == 1


def test_three_verified_groups_from_one_family_cannot_complete(tmp_path: Path) -> None:
    sources = tuple(
        _source(f"https://papers.example.org/{index}", f"ev_{index}", "paper_index")
        for index in range(3)
    )
    initial = _set(sources[0], gaps=("missing_family_diversity",))
    after = _set(*sources, gaps=(), anchor="same_family")
    backend = FakeBackend(
        [
            InvestigationRoundOutcome(
                status="completed",
                evidence=after,
                critic_receipt=_receipt(
                    "critic_same_family",
                    evidence_ids=tuple(f"ev_{index}" for index in range(3)),
                ),
                next_questions=(),
                converged=True,
                tool_receipts=(),
                model_receipts=(),
                child_task_ids=(),
                cost_usd=0.1,
                wall_seconds=0.1,
            )
        ]
    )

    receipt = InvestigationLoop(backend=backend, state_dir=tmp_path).run(
        "dossier_1", _contract(), initial_evidence=initial
    )

    assert receipt.status == "blocked_missing_evidence"
    assert receipt.independent_source_count == 3
    assert receipt.verified_source_family_count == 1
    assert receipt.completed_task_count == 0


@pytest.mark.parametrize("claim_problem", ("unresolved_gap", "contradicting_evidence"))
def test_final_claim_with_open_gap_or_counterevidence_cannot_complete(
    tmp_path: Path,
    claim_problem: str,
) -> None:
    official = _source("https://lab.example.org/result", "ev_official", "official_blog")
    paper = _source("https://arxiv.org/abs/2606.12345", "ev_paper", "paper_index")
    code = _source("https://github.com/lab/result", "ev_code", "code_repository")
    initial = _set(official, gaps=("missing_support",))
    after = _set(official, paper, code, gaps=(), anchor="claim_gate")
    final_claim = EvidenceClaim(
        claim_id="claim_contested",
        normalized_proposition="The method is ready for the claimed deployment.",
        claim_type="inference",
        supporting_evidence_ids=("ev_official", "ev_paper"),
        contradicting_evidence_ids=("ev_code",) if claim_problem == "contradicting_evidence" else (),
        confidence=0.7,
        unresolved_gaps=("missing_external_replication",) if claim_problem == "unresolved_gap" else (),
    )
    backend = FakeBackend(
        [
            InvestigationRoundOutcome(
                status="completed",
                evidence=after,
                critic_receipt=_receipt(
                    "critic_claim_gate",
                    evidence_ids=("ev_official", "ev_paper", "ev_code"),
                ),
                next_questions=(),
                converged=True,
                tool_receipts=(),
                model_receipts=(),
                child_task_ids=(),
                cost_usd=0.1,
                wall_seconds=0.1,
            )
        ],
        InvestigationSynthesisOutcome(
            status="completed",
            receipt=_receipt(
                "synthesis_claim_gate",
                stage="synthesis",
                evidence_ids=("ev_official", "ev_paper", "ev_code"),
            ),
            final_claims=(final_claim,),
            unresolved_gaps=(),
            summary="Contested synthesis fixture.",
            next_questions=(),
            child_task_ids=(),
        ),
    )

    receipt = InvestigationLoop(backend=backend, state_dir=tmp_path).run(
        "dossier_1", _contract(), initial_evidence=initial
    )

    assert receipt.status == "blocked_missing_evidence"
    assert receipt.completed_task_count == 0


def test_low_contradiction_requires_explicit_noncritical_gap_permission(
    tmp_path: Path,
) -> None:
    official = _source("https://lab.example.org/result", "ev_official", "official_blog")
    paper = _source("https://arxiv.org/abs/2606.12345", "ev_paper", "paper_index")
    code = _source("https://github.com/lab/result", "ev_code", "code_repository")
    initial = _set(official)
    contradiction = EvidenceContradiction(
        contradiction_id="contra_low",
        proposition="One noncritical benchmark slice differs.",
        severity="low",
        evidence_ids=("ev_official", "ev_paper"),
        resolved=False,
    )
    after = _set(
        official,
        paper,
        code,
        contradictions=(contradiction,),
        anchor="low_contradiction",
    )

    def run(allow: bool, state_dir: Path):
        claim = EvidenceClaim(
            claim_id="claim_bounded",
            normalized_proposition="The bounded result is supported outside the disputed slice.",
            claim_type="inference",
            supporting_evidence_ids=("ev_official", "ev_paper", "ev_code"),
            contradicting_evidence_ids=(),
            confidence=0.7,
            unresolved_gaps=(),
        )
        backend = FakeBackend(
            [
                InvestigationRoundOutcome(
                    status="completed",
                    evidence=after,
                    critic_receipt=_receipt(
                        f"critic_low_{allow}",
                        evidence_ids=("ev_official", "ev_paper", "ev_code"),
                    ),
                    next_questions=("Resolve or bound contra_low.",),
                    converged=True,
                    tool_receipts=(),
                    model_receipts=(),
                    child_task_ids=(),
                    cost_usd=0.1,
                    wall_seconds=0.1,
                )
            ],
            InvestigationSynthesisOutcome(
                status="completed",
                receipt=_receipt(
                    f"synthesis_low_{allow}",
                    stage="synthesis",
                    evidence_ids=("ev_official", "ev_paper", "ev_code"),
                ),
                final_claims=(claim,),
                unresolved_gaps=(),
                summary="Bounded noncritical disagreement.",
                next_questions=(),
                child_task_ids=(),
            ),
        )
        return InvestigationLoop(backend=backend, state_dir=state_dir).run(
            "dossier_1",
            _contract(allow_noncritical_gaps=allow),
            initial_evidence=initial,
        )

    denied = run(False, tmp_path / "denied")
    allowed = run(True, tmp_path / "allowed")

    assert denied.status == "blocked_missing_evidence"
    assert allowed.status == "completed_with_gaps"


@pytest.mark.parametrize(
    ("stage", "status", "fallback_used", "expected"),
    [
        ("critic", "completed", True, "failed_quality_gate"),
        ("critic", "blocked", False, "blocked_model_unavailable"),
        ("critic", "failed", False, "blocked_model_unavailable"),
    ],
)
def test_critic_fallback_or_failure_cannot_satisfy_completion(
    tmp_path: Path,
    stage: str,
    status: str,
    fallback_used: bool,
    expected: str,
) -> None:
    seed = _source("https://example.org/seed", "ev_seed")
    paper = _source("https://arxiv.org/abs/2606.12345", "ev_paper", "paper")
    code = _source("https://github.com/lab/repo", "ev_code", "code_repository")
    initial = _set(seed)
    backend = FakeBackend(
        [
            InvestigationRoundOutcome(
                status="completed",
                evidence=_set(seed, paper, code, anchor="round"),
                critic_receipt=_receipt(
                    "critic_bad",
                    stage=stage,
                    status=status,
                    fallback_used=fallback_used,
                    error_type="provider_failure" if status != "completed" else None,
                    evidence_ids=("ev_seed", "ev_paper", "ev_code"),
                ),
                next_questions=(),
                converged=True,
                tool_receipts=(),
                model_receipts=(),
                child_task_ids=(),
                cost_usd=0.0,
                wall_seconds=0.2,
            )
        ]
    )

    receipt = InvestigationLoop(backend=backend, state_dir=tmp_path).run(
        "dossier_1", _contract(), initial_evidence=initial
    )

    assert receipt.status == expected
    assert receipt.completed_task_count == 0


def test_budget_exhaustion_is_deferred_not_completed(tmp_path: Path) -> None:
    seed = _source("https://example.org/seed", "ev_seed")
    initial = _set(seed, gaps=("missing_source",))
    backend = FakeBackend(
        [
            InvestigationRoundOutcome(
                status="deferred_budget",
                evidence=initial,
                critic_receipt=_receipt(
                    "critic_not_run", status="blocked", error_type="budget_exhausted"
                ),
                next_questions=(),
                converged=False,
                tool_receipts=(),
                model_receipts=(),
                child_task_ids=(),
                cost_usd=0.0,
                wall_seconds=0.0,
            )
        ]
    )

    receipt = InvestigationLoop(backend=backend, state_dir=tmp_path).run(
        "dossier_1", _contract(), initial_evidence=initial
    )

    assert receipt.status == "deferred_budget"
    assert receipt.completed_task_count == 0


def test_resume_reuses_governed_round_call_after_crash_before_receipt_persist(
    tmp_path: Path,
) -> None:
    seed = _source("https://example.org/seed", "ev_seed")
    paper = _source("https://arxiv.org/abs/2606.12345", "ev_paper", "paper")
    code = _source("https://github.com/lab/repo", "ev_code", "code_repository")
    initial = _set(seed)
    claim = EvidenceClaim(
        claim_id="claim_resume",
        normalized_proposition="The resumed result remains grounded.",
        claim_type="fact",
        supporting_evidence_ids=("ev_seed", "ev_paper", "ev_code"),
        contradicting_evidence_ids=(),
        confidence=0.8,
        unresolved_gaps=(),
    )
    backend = FakeBackend(
        [
            InvestigationRoundOutcome(
                status="completed",
                evidence=_set(seed, paper, code, claims=(claim,), anchor="round"),
                critic_receipt=_receipt(
                    "critic_resume",
                    evidence_ids=("ev_seed", "ev_paper", "ev_code"),
                ),
                next_questions=(),
                converged=True,
                tool_receipts=(),
                model_receipts=(),
                child_task_ids=(),
                cost_usd=0.1,
                wall_seconds=0.1,
            )
        ],
        InvestigationSynthesisOutcome(
            status="completed",
            receipt=_receipt(
                "synthesis_resume",
                stage="synthesis",
                evidence_ids=("ev_seed", "ev_paper", "ev_code"),
            ),
            final_claims=(claim,),
            unresolved_gaps=(),
            summary="Grounded after resume.",
            next_questions=(),
            child_task_ids=(),
        ),
    )
    fired = False

    def crash(stage: str, receipt_id: str) -> None:
        nonlocal fired
        if stage == "after_round_execution_before_persist" and not fired:
            fired = True
            raise SystemExit(receipt_id)

    loop = InvestigationLoop(backend=backend, state_dir=tmp_path, crash_hook=crash)
    with pytest.raises(SystemExit):
        loop.run("dossier_1", _contract(), initial_evidence=initial)

    receipt = InvestigationLoop(backend=backend, state_dir=tmp_path).run(
        "dossier_1", _contract(), initial_evidence=initial
    )

    assert receipt.status == "completed_validated"
    round_call_ids = [key for key in backend.external_calls if key.startswith("round_")]
    assert len(round_call_ids) == 1
    assert backend.external_calls[round_call_ids[0]] == 1
    assert len(receipt.round_receipts) == 1


def test_changed_initial_evidence_starts_a_new_versioned_journal(tmp_path: Path) -> None:
    seed = _source("https://example.org/seed", "ev_seed")
    paper = _source("https://arxiv.org/abs/2606.12345", "ev_paper", "paper")
    initial = _set(seed, gaps=("missing_independent_sources",))
    expanded = _set(seed, paper, gaps=("missing_code",), anchor="expanded")

    first_backend = FakeBackend(
        [
            InvestigationRoundOutcome(
                status="blocked_model_unavailable",
                evidence=initial,
                critic_receipt=_receipt(
                    "critic_first_evidence",
                    status="blocked",
                    error_type="http_503",
                    evidence_ids=initial.evidence_ids,
                ),
                next_questions=(),
                converged=False,
                tool_receipts=(),
                model_receipts=(),
                child_task_ids=(),
                cost_usd=0.0,
                wall_seconds=0.0,
            )
        ]
    )
    first = InvestigationLoop(backend=first_backend, state_dir=tmp_path).run(
        "dossier_1", _contract(), initial_evidence=initial
    )

    second_backend = FakeBackend(
        [
            InvestigationRoundOutcome(
                status="blocked_model_unavailable",
                evidence=expanded,
                critic_receipt=_receipt(
                    "critic_expanded_evidence",
                    status="blocked",
                    error_type="http_503",
                    evidence_ids=expanded.evidence_ids,
                ),
                next_questions=(),
                converged=False,
                tool_receipts=(),
                model_receipts=(),
                child_task_ids=(),
                cost_usd=0.0,
                wall_seconds=0.0,
            )
        ]
    )
    second = InvestigationLoop(backend=second_backend, state_dir=tmp_path).run(
        "dossier_1", _contract(), initial_evidence=expanded
    )

    assert first.initial_evidence.anchor_sha256 == initial.anchor_sha256
    assert second.initial_evidence.anchor_sha256 == expanded.anchor_sha256
    assert first.journal_path != second.journal_path
    assert len(list(tmp_path.glob("investigation-*.jsonl"))) == 2
    assert sum(second_backend.external_calls.values()) == 1


def test_changed_contract_starts_a_new_versioned_journal(tmp_path: Path) -> None:
    seed = _source("https://example.org/seed", "ev_seed")
    initial = _set(seed, gaps=("missing_independent_sources",))

    def blocked_backend(receipt_id: str) -> FakeBackend:
        return FakeBackend(
            [
                InvestigationRoundOutcome(
                    status="blocked_model_unavailable",
                    evidence=initial,
                    critic_receipt=_receipt(
                        receipt_id,
                        status="blocked",
                        error_type="http_503",
                        evidence_ids=initial.evidence_ids,
                    ),
                    next_questions=(),
                    converged=False,
                    tool_receipts=(),
                    model_receipts=(),
                    child_task_ids=(),
                    cost_usd=0.0,
                    wall_seconds=0.0,
                )
            ]
        )

    first_contract = _contract(max_wall_seconds=120.0)
    second_contract = _contract(max_wall_seconds=60.0)
    first = InvestigationLoop(
        backend=blocked_backend("critic_first_contract"), state_dir=tmp_path
    ).run("dossier_1", first_contract, initial_evidence=initial)
    second_backend = blocked_backend("critic_second_contract")
    second = InvestigationLoop(backend=second_backend, state_dir=tmp_path).run(
        "dossier_1", second_contract, initial_evidence=initial
    )

    assert first.contract.anchor_sha256 != second.contract.anchor_sha256
    assert first.journal_path != second.journal_path
    assert len(list(tmp_path.glob("investigation-*.jsonl"))) == 2
    assert sum(second_backend.external_calls.values()) == 1


def test_receipt_journal_rejects_tampering(tmp_path: Path) -> None:
    seed = _source("https://example.org/seed", "ev_seed")
    initial = _set(seed, gaps=("missing_source",))
    backend = FakeBackend(
        [
            InvestigationRoundOutcome(
                status="blocked_model_unavailable",
                evidence=initial,
                critic_receipt=_receipt(
                    "critic_blocked", status="blocked", error_type="http_503"
                ),
                next_questions=(),
                converged=False,
                tool_receipts=(),
                model_receipts=(),
                child_task_ids=(),
                cost_usd=0,
                wall_seconds=0,
            )
        ]
    )
    loop = InvestigationLoop(
        backend=backend,
        state_dir=tmp_path,
        integrity_key=b"task-10-journal-integrity-key-32b!!",
    )
    loop.run("dossier_1", _contract(), initial_evidence=initial)
    journal = next(tmp_path.glob("investigation-*.jsonl"))
    rows = journal.read_text(encoding="utf-8").splitlines()
    payload = __import__("json").loads(rows[0])
    payload["payload"]["status"] = "completed"
    rows[0] = __import__("json").dumps(payload, sort_keys=True)
    journal.write_text("\n".join(rows) + "\n", encoding="utf-8")

    with pytest.raises(ValueError, match="HMAC"):
        InvestigationLoop(
            backend=backend,
            state_dir=tmp_path,
            integrity_key=b"task-10-journal-integrity-key-32b!!",
        ).run("dossier_1", _contract(), initial_evidence=initial)
