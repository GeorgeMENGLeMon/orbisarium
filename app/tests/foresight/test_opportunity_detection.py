from __future__ import annotations

import datetime as dt
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

import getinfo.foresight.actions as action_module
import getinfo.foresight.trajectories as trajectory_module
from getinfo.foresight.actions import ActionAccessClass, ActionBudget, compile_action
from getinfo.foresight.convergence import (
    ConvergenceBranch,
    WeakSignal,
    detect_convergence,
    promote_weak_signal,
)
from getinfo.foresight.opportunities import (
    CausalHypothesis,
    OpportunityVector,
    PersonalPrior,
    detect_opportunity,
    rank_opportunities,
)
from getinfo.foresight.trajectories import (
    CoverageReceipt,
    TrajectoryObservation,
    build_trajectory,
)
from getinfo.utils import load_data


UTC = dt.UTC
NOW = dt.datetime(2026, 7, 11, 12, 0, tzinfo=UTC)


def _observation(
    suffix: str,
    *,
    days_ago: int,
    value: float,
    group: str | None = None,
    provenance_kind: str = "official_release",
    signal_kind: str = "release_activity",
    unit: str | None = None,
) -> TrajectoryObservation:
    values: dict[str, object] = {
        "dossier_id": "dossier_frontier",
        "evidence_id": f"ev_{suffix}",
        "source_id": f"source_{suffix}",
        "independence_group": group or f"group_{suffix}",
        "observed_at": NOW - dt.timedelta(days=days_ago),
        "signal_kind": signal_kind,
        "value": value,
        "provenance_kind": provenance_kind,
    }
    if unit is not None:
        values["unit"] = unit
    return TrajectoryObservation(**values)  # type: ignore[arg-type]


def _coverage(*, complete: bool) -> CoverageReceipt:
    groups = ("group_old", "group_mid", "group_new")
    return CoverageReceipt(
        receipt_id="coverage_30d",
        window_days=30,
        window_start=NOW - dt.timedelta(days=30),
        window_end=NOW,
        expected_source_groups=groups,
        observed_source_groups=groups,
        missing_intervals=(
            ()
            if complete
            else ((NOW - dt.timedelta(days=9), NOW - dt.timedelta(days=3)),)
        ),
        collection_status="complete" if complete else "partial",
    )


def _branch(
    actor_id: str,
    *,
    group: str,
    evidence_id: str,
    source_id: str | None = None,
    counts_as_independent: bool = True,
) -> ConvergenceBranch:
    source = SimpleNamespace(
        source_id=source_id or f"source_{actor_id}",
        independence_group=group,
        evidence_ids=(evidence_id,),
        provenance_kind="primary_research",
        counts_as_independent=counts_as_independent,
    )
    return ConvergenceBranch.from_source_identity(
        source,
        actor_id=actor_id,
        actor_kind="lab",
        field="world_models",
        observed_at=NOW - dt.timedelta(days=1),
    )


def _causal_hypothesis() -> CausalHypothesis:
    return CausalHypothesis(
        catalyst="Three independent labs released controllable simulators.",
        mechanism="Shared evaluation pain redirects work toward intervention tests.",
        alternative_explanations=("A common benchmark temporarily synchronized releases.",),
        counterfactual="Without the releases, intervention-test adoption would remain flat.",
        observable_discriminators=("Independent repositories add intervention metrics.",),
        reversal_evidence=("Adoption disappears after the benchmark cycle.",),
    )


def _opportunity(
    opportunity_id: str,
    *,
    expires_at: dt.datetime | None = None,
    competition: float = 0.3,
    tractability: float = 0.8,
    user_fit: float = 0.5,
    public_confidence: float = 0.78,
) -> OpportunityVector:
    return OpportunityVector(
        opportunity_id=opportunity_id,
        dossier_id="dossier_frontier",
        opportunity_type="research",
        why_now="Independent releases make intervention evaluation testable now.",
        enabling_changes=("Public simulator code", "Comparable intervention metrics"),
        prerequisites=("Read the three release reports", "Reproduce one baseline"),
        competition=competition,
        expected_value=0.86,
        cost=0.25,
        reversibility=0.95,
        user_fit=user_fit,
        uncertainty=0.22,
        evidence_ids=("ev_lab_a", "ev_lab_b", "ev_lab_c"),
        source_ids=("source_lab_a", "source_lab_b", "source_lab_c"),
        expires_at=expires_at or NOW + dt.timedelta(days=21),
        novelty=0.82,
        independent_convergence=0.9,
        enabling_change_strength=0.84,
        expected_information_gain=0.88,
        tractability=tractability,
        public_confidence=public_confidence,
        falsifiers=("No independent intervention metric appears before expiry.",),
        causal_hypothesis=_causal_hypothesis(),
    )


def test_trajectory_requires_time_and_source_independence() -> None:
    one_timestamp = (
        _observation("a", days_ago=2, value=1.0, group="group_a"),
        _observation("b", days_ago=2, value=2.0, group="group_b"),
    )
    with pytest.raises(ValueError, match="two distinct timestamps"):
        build_trajectory(
            dossier_id="dossier_frontier",
            observations=one_timestamp,
            coverage=_coverage(complete=True),
            window_days=30,
            as_of=NOW,
        )

    one_source_family = (
        _observation("a", days_ago=20, value=1.0, group="same_origin"),
        _observation("b", days_ago=2, value=2.0, group="same_origin"),
    )
    with pytest.raises(ValueError, match="two independent source groups"):
        build_trajectory(
            dossier_id="dossier_frontier",
            observations=one_source_family,
            coverage=_coverage(complete=True),
            window_days=30,
            as_of=NOW,
        )


def test_missing_collection_coverage_prevents_false_deceleration() -> None:
    observations = (
        _observation("old", days_ago=24, value=3.0),
        _observation("mid", days_ago=14, value=2.0),
        _observation("new", days_ago=2, value=1.0),
    )

    partial = build_trajectory(
        dossier_id="dossier_frontier",
        observations=observations,
        coverage=_coverage(complete=False),
        window_days=30,
        as_of=NOW,
    )
    complete = build_trajectory(
        dossier_id="dossier_frontier",
        observations=observations,
        coverage=_coverage(complete=True),
        window_days=30,
        as_of=NOW,
    )

    assert partial.direction == "insufficient_coverage"
    assert partial.uncertainty > complete.uncertainty
    assert complete.direction == "decelerating"
    assert complete.change_points


def test_coverage_receipt_requires_exact_window_and_bounded_declared_gaps() -> None:
    with pytest.raises(ValueError, match="exactly 30 days"):
        CoverageReceipt(
            receipt_id="coverage_short",
            window_days=30,
            window_start=NOW - dt.timedelta(days=1),
            window_end=NOW,
            expected_source_groups=("group_a", "group_b"),
            observed_source_groups=("group_a", "group_b"),
            missing_intervals=(),
            collection_status="complete",
        )
    with pytest.raises(ValueError, match="inside the coverage window"):
        CoverageReceipt(
            receipt_id="coverage_bad_gap",
            window_days=30,
            window_start=NOW - dt.timedelta(days=30),
            window_end=NOW,
            expected_source_groups=("group_a", "group_b"),
            observed_source_groups=("group_a",),
            missing_intervals=((NOW - dt.timedelta(days=31), NOW - dt.timedelta(days=29)),),
            collection_status="partial",
        )
    with pytest.raises(ValueError, match="complete coverage cannot declare gaps"):
        CoverageReceipt(
            receipt_id="coverage_complete_gap",
            window_days=30,
            window_start=NOW - dt.timedelta(days=30),
            window_end=NOW,
            expected_source_groups=("group_a", "group_b"),
            observed_source_groups=("group_a", "group_b"),
            missing_intervals=((NOW - dt.timedelta(days=5), NOW - dt.timedelta(days=4)),),
            collection_status="complete",
        )


def test_trajectory_rejects_shifted_coverage_and_fabricated_observed_groups() -> None:
    observations = (
        _observation("old", days_ago=24, value=3.0),
        _observation("mid", days_ago=14, value=2.0),
        _observation("new", days_ago=2, value=1.0),
    )
    shifted = CoverageReceipt(
        receipt_id="coverage_shifted",
        window_days=30,
        window_start=NOW - dt.timedelta(days=31),
        window_end=NOW - dt.timedelta(days=1),
        expected_source_groups=("group_old", "group_mid", "group_new"),
        observed_source_groups=("group_old", "group_mid", "group_new"),
        missing_intervals=(),
        collection_status="complete",
    )
    fabricated = CoverageReceipt(
        receipt_id="coverage_fabricated_group",
        window_days=30,
        window_start=NOW - dt.timedelta(days=30),
        window_end=NOW,
        expected_source_groups=("group_old", "group_mid", "group_new", "group_fabricated"),
        observed_source_groups=("group_old", "group_mid", "group_new", "group_fabricated"),
        missing_intervals=(),
        collection_status="complete",
    )

    with pytest.raises(ValueError, match="exact trajectory interval"):
        build_trajectory(
            dossier_id="dossier_frontier",
            observations=observations,
            coverage=shifted,
            window_days=30,
            as_of=NOW,
        )
    with pytest.raises(ValueError, match="observed source groups"):
        build_trajectory(
            dossier_id="dossier_frontier",
            observations=observations,
            coverage=fabricated,
            window_days=30,
            as_of=NOW,
        )
    valid = build_trajectory(
        dossier_id="dossier_frontier",
        observations=observations,
        coverage=_coverage(complete=True),
        window_days=30,
        as_of=NOW,
    )
    with pytest.raises(ValueError, match="exact interval"):
        replace(valid, as_of=NOW + dt.timedelta(days=1))


def test_generated_or_fallback_observations_cannot_form_a_trajectory() -> None:
    observations = (
        _observation(
            "generated",
            days_ago=20,
            value=1.0,
            provenance_kind="generated_synthesis",
        ),
        _observation(
            "fallback",
            days_ago=2,
            value=2.0,
            provenance_kind="deterministic_fallback",
        ),
    )

    with pytest.raises(ValueError, match="world observations"):
        build_trajectory(
            dossier_id="dossier_frontier",
            observations=observations,
            coverage=_coverage(complete=True),
            window_days=30,
            as_of=NOW,
        )


def test_unrelated_paper_and_developer_series_require_normalization_contract() -> None:
    observations = (
        _observation(
            "paper",
            days_ago=20,
            value=4,
            group="group_paper",
            signal_kind="paper_count",
            unit="papers",
        ),
        _observation(
            "developer",
            days_ago=2,
            value=0.8,
            group="group_developer",
            signal_kind="developer_score",
            unit="score_points",
        ),
    )
    coverage = CoverageReceipt(
        receipt_id="coverage_unrelated_series",
        window_days=30,
        window_start=NOW - dt.timedelta(days=30),
        window_end=NOW,
        expected_source_groups=("group_paper", "group_developer"),
        observed_source_groups=("group_paper", "group_developer"),
        missing_intervals=(),
        collection_status="complete",
    )

    with pytest.raises(ValueError, match="normalization contract"):
        build_trajectory(
            dossier_id="dossier_frontier",
            observations=observations,
            coverage=coverage,
            window_days=30,
            as_of=NOW,
        )


def test_same_signal_with_incompatible_units_is_rejected() -> None:
    observations = (
        _observation(
            "paper_count",
            days_ago=20,
            value=4,
            group="group_paper_count",
            signal_kind="paper_count",
            unit="papers",
        ),
        _observation(
            "paper_score",
            days_ago=2,
            value=0.8,
            group="group_paper_score",
            signal_kind="paper_count",
            unit="score_points",
        ),
    )
    coverage = CoverageReceipt(
        receipt_id="coverage_incompatible_units",
        window_days=30,
        window_start=NOW - dt.timedelta(days=30),
        window_end=NOW,
        expected_source_groups=("group_paper_count", "group_paper_score"),
        observed_source_groups=("group_paper_count", "group_paper_score"),
        missing_intervals=(),
        collection_status="complete",
    )

    with pytest.raises(ValueError, match="normalized unit"):
        build_trajectory(
            dossier_id="dossier_frontier",
            observations=observations,
            coverage=coverage,
            window_days=30,
            as_of=NOW,
        )


def test_explicit_normalization_contract_can_bind_mixed_series() -> None:
    contract_type = getattr(trajectory_module, "TrajectoryNormalizationContract")
    contract = contract_type(
        contract_id="normalize_frontier_activity_v1",
        input_series=(
            ("paper_count", "papers"),
            ("developer_score", "score_points"),
        ),
        output_signal_kind="frontier_activity_index",
        output_unit="index_points",
        method="precomputed z-score aggregation",
        evidence_ids=("ev_normalization_method",),
    )
    observations = (
        _observation(
            "paper_normalized",
            days_ago=20,
            value=0.4,
            group="group_paper_normalized",
            signal_kind="paper_count",
            unit="papers",
        ),
        _observation(
            "developer_normalized",
            days_ago=2,
            value=0.8,
            group="group_developer_normalized",
            signal_kind="developer_score",
            unit="score_points",
        ),
    )
    coverage = CoverageReceipt(
        receipt_id="coverage_normalized_series",
        window_days=30,
        window_start=NOW - dt.timedelta(days=30),
        window_end=NOW,
        expected_source_groups=(
            "group_paper_normalized",
            "group_developer_normalized",
        ),
        observed_source_groups=(
            "group_paper_normalized",
            "group_developer_normalized",
        ),
        missing_intervals=(),
        collection_status="complete",
    )

    trajectory = build_trajectory(
        dossier_id="dossier_frontier",
        observations=observations,
        coverage=coverage,
        normalization_contract=contract,
        window_days=30,
        as_of=NOW,
    )

    assert trajectory.signal_kind == "frontier_activity_index"
    assert trajectory.unit == "index_points"
    assert trajectory.normalization_contract_id == contract.contract_id


def test_unknown_provenance_is_not_a_world_observation() -> None:
    observations = (
        _observation(
            "unknown_a",
            days_ago=20,
            value=1.0,
            provenance_kind="new_model_generated_kind",
        ),
        _observation(
            "unknown_b",
            days_ago=2,
            value=2.0,
            provenance_kind="new_model_generated_kind",
        ),
    )

    with pytest.raises(ValueError, match="world observations"):
        build_trajectory(
            dossier_id="dossier_frontier",
            observations=observations,
            coverage=_coverage(complete=True),
            window_days=30,
            as_of=NOW,
        )


def test_dependent_reposts_collapse_and_cannot_create_convergence() -> None:
    branches = (
        _branch("lab_a", group="origin_one", evidence_id="ev_post"),
        _branch("lab_b", group="origin_one", evidence_id="ev_mirror"),
        _branch("lab_c", group="origin_one", evidence_id="ev_repost"),
    )

    signal = detect_convergence(
        dossier_id="dossier_frontier",
        branches=branches,
        shared_bottleneck="intervention evaluation",
        direction="adopt intervention metrics",
        alternatives=("release timing is coincidental",),
        expires_at=NOW + dt.timedelta(days=30),
        minimum_independent_branches=3,
    )

    assert signal is None


def test_shared_source_or_evidence_cannot_be_relabelled_as_independent_convergence() -> None:
    shared_source = detect_convergence(
        dossier_id="dossier_frontier",
        branches=(
            _branch(
                "lab_a",
                group="claimed_a",
                evidence_id="ev_a",
                source_id="source_same_origin",
            ),
            _branch(
                "lab_b",
                group="claimed_b",
                evidence_id="ev_b",
                source_id="source_same_origin",
            ),
            _branch(
                "lab_c",
                group="claimed_c",
                evidence_id="ev_c",
                source_id="source_same_origin",
            ),
        ),
        shared_bottleneck="intervention evaluation",
        direction="adopt intervention metrics",
        alternatives=("the branches copied one source",),
        expires_at=NOW + dt.timedelta(days=30),
    )
    shared_evidence = detect_convergence(
        dossier_id="dossier_frontier",
        branches=(
            _branch("lab_a", group="claimed_a", evidence_id="ev_same"),
            _branch("lab_b", group="claimed_b", evidence_id="ev_same"),
            _branch("lab_c", group="claimed_c", evidence_id="ev_same"),
        ),
        shared_bottleneck="intervention evaluation",
        direction="adopt intervention metrics",
        alternatives=("the branches copied one observation",),
        expires_at=NOW + dt.timedelta(days=30),
    )

    assert shared_source is None
    assert shared_evidence is None


def test_unknown_provenance_cannot_create_convergence() -> None:
    branches = tuple(
        ConvergenceBranch(
            actor_id=f"lab_{suffix}",
            actor_kind="lab",
            field="world_models",
            source_id=f"source_{suffix}",
            independence_group=f"origin_{suffix}",
            evidence_ids=(f"ev_{suffix}",),
            provenance_kind="new_model_generated_kind",
            observed_at=NOW,
        )
        for suffix in ("a", "b", "c")
    )

    assert detect_convergence(
        dossier_id="dossier_frontier",
        branches=branches,
        shared_bottleneck="intervention evaluation",
        direction="adopt intervention metrics",
        alternatives=("the input is synthetic",),
        expires_at=NOW + dt.timedelta(days=30),
    ) is None


def test_three_independent_labs_create_source_grounded_convergence() -> None:
    signal = detect_convergence(
        dossier_id="dossier_frontier",
        branches=(
            _branch("lab_a", group="origin_a", evidence_id="ev_lab_a"),
            _branch("lab_b", group="origin_b", evidence_id="ev_lab_b"),
            _branch("lab_c", group="origin_c", evidence_id="ev_lab_c"),
        ),
        shared_bottleneck="intervention evaluation",
        direction="adopt intervention metrics",
        alternatives=("a shared benchmark caused temporary alignment",),
        expires_at=NOW + dt.timedelta(days=30),
        minimum_independent_branches=3,
    )

    assert signal is not None
    assert signal.dependence_groups == ("origin_a", "origin_b", "origin_c")
    assert signal.labs_or_projects == ("lab_a", "lab_b", "lab_c")
    assert signal.evidence_by_branch["lab_a"] == ("ev_lab_a",)
    assert signal.source_ids == ("source_lab_a", "source_lab_b", "source_lab_c")


def test_opportunity_detection_derives_public_evidence_from_typed_signals() -> None:
    observations = (
        _observation("old", days_ago=24, value=1.0),
        _observation("mid", days_ago=14, value=2.0),
        _observation("new", days_ago=2, value=3.0),
    )
    trajectory = build_trajectory(
        dossier_id="dossier_frontier",
        observations=observations,
        coverage=_coverage(complete=True),
        window_days=30,
        as_of=NOW,
    )
    convergence = detect_convergence(
        dossier_id="dossier_frontier",
        branches=(
            _branch("lab_a", group="origin_a", evidence_id="ev_lab_a"),
            _branch("lab_b", group="origin_b", evidence_id="ev_lab_b"),
            _branch("lab_c", group="origin_c", evidence_id="ev_lab_c"),
        ),
        shared_bottleneck="intervention evaluation",
        direction="adopt intervention metrics",
        alternatives=("a shared benchmark caused temporary alignment",),
        expires_at=NOW + dt.timedelta(days=30),
    )
    assert convergence is not None

    opportunity = detect_opportunity(
        opportunity_id="opp_detected",
        dossier_id="dossier_frontier",
        opportunity_type="research",
        why_now="The trajectory and independent convergence expose a testable gap.",
        enabling_changes=("Open simulator implementations",),
        prerequisites=("Reproduce one baseline",),
        competition=0.2,
        expected_value=0.82,
        cost=0.2,
        reversibility=0.9,
        user_fit=0.8,
        uncertainty=0.2,
        expires_at=NOW + dt.timedelta(days=20),
        novelty=0.85,
        enabling_change_strength=0.8,
        expected_information_gain=0.9,
        tractability=0.8,
        public_confidence=0.78,
        falsifiers=("Independent adoption stops before expiry.",),
        causal_hypothesis=_causal_hypothesis(),
        trajectory=trajectory,
        convergence=convergence,
        now=NOW,
    )

    assert set(trajectory.evidence_ids) <= set(opportunity.evidence_ids)
    assert set(convergence.evidence_ids) <= set(opportunity.evidence_ids)
    assert opportunity.independent_convergence == convergence.strength
    assert set(convergence.source_ids) <= set(opportunity.source_ids)


def test_weak_signal_promotion_requires_adopter_and_enabling_evidence() -> None:
    weak = WeakSignal(
        signal_id="weak_intervention_eval",
        dossier_id="dossier_frontier",
        first_seen_evidence_id="ev_first",
        first_seen_at=NOW - dt.timedelta(days=10),
        rarity=0.9,
        novelty=0.85,
        diffusion_stage="isolated",
        credible_adopters=(),
        enabling_conditions=(),
        counter_signal_evidence_ids=("ev_counter",),
        promotion_state="candidate",
        evidence_ids=("ev_first", "ev_counter"),
        source_ids=("source_first", "source_counter"),
        expires_at=NOW + dt.timedelta(days=20),
    )

    with pytest.raises(ValueError, match="credible adopter evidence"):
        promote_weak_signal(weak, now=NOW)

    promoted = promote_weak_signal(
        weak,
        credible_adopters=("lab_a",),
        adopter_evidence_ids=("ev_adopter",),
        enabling_conditions=("open intervention benchmark",),
        enabling_evidence_ids=("ev_enabler",),
        source_ids=("source_adopter", "source_enabler"),
        now=NOW,
    )

    assert promoted.promotion_state == "promoted"
    assert promoted.credible_adopters == ("lab_a",)
    assert {"ev_adopter", "ev_enabler"} <= set(promoted.evidence_ids)


def test_weak_signal_expiry_and_terminal_states_block_promotion() -> None:
    with pytest.raises(ValueError, match="expires_at must follow first_seen_at"):
        WeakSignal(
            signal_id="weak_invalid_time",
            dossier_id="dossier_frontier",
            first_seen_evidence_id="ev_first",
            first_seen_at=NOW,
            rarity=0.9,
            novelty=0.85,
            diffusion_stage="isolated",
            credible_adopters=(),
            enabling_conditions=(),
            counter_signal_evidence_ids=(),
            promotion_state="candidate",
            evidence_ids=("ev_first",),
            source_ids=("source_first",),
            expires_at=NOW,
        )
    candidate = WeakSignal(
        signal_id="weak_lifecycle",
        dossier_id="dossier_frontier",
        first_seen_evidence_id="ev_first",
        first_seen_at=NOW - dt.timedelta(days=10),
        rarity=0.9,
        novelty=0.85,
        diffusion_stage="isolated",
        credible_adopters=(),
        enabling_conditions=(),
        counter_signal_evidence_ids=(),
        promotion_state="candidate",
        evidence_ids=("ev_first",),
        source_ids=("source_first",),
        expires_at=NOW + dt.timedelta(days=1),
    )
    promotion = {
        "credible_adopters": ("lab_a",),
        "adopter_evidence_ids": ("ev_adopter",),
        "enabling_conditions": ("open benchmark",),
        "enabling_evidence_ids": ("ev_enabler",),
        "source_ids": ("source_adopter", "source_enabler"),
    }

    for state in ("rejected", "expired"):
        with pytest.raises(ValueError, match="candidate"):
            promote_weak_signal(replace(candidate, promotion_state=state), now=NOW, **promotion)
    with pytest.raises(ValueError, match="expired"):
        promote_weak_signal(
            candidate,
            now=candidate.expires_at + dt.timedelta(seconds=1),
            **promotion,
        )


def test_opportunity_ranking_honors_expiry_competition_and_personal_prior_separation() -> None:
    tractable = _opportunity("opp_tractable", competition=0.1, tractability=0.9, user_fit=0.4)
    crowded = _opportunity("opp_crowded", competition=0.9, tractability=0.3, user_fit=0.4)
    expired = _opportunity("opp_expired", expires_at=NOW - dt.timedelta(seconds=1))

    public_order = rank_opportunities((crowded, expired, tractable), now=NOW)
    personalized = rank_opportunities(
        (tractable, crowded),
        now=NOW,
        personal_priors=(
            PersonalPrior(
                opportunity_id="opp_crowded",
                affinity=1.0,
                rationale="This is the user's current research program.",
            ),
        ),
    )

    assert [item.opportunity_id for item in public_order] == ["opp_tractable", "opp_crowded"]
    assert personalized[0].opportunity_id == "opp_crowded"
    assert personalized[0].public_confidence == crowded.public_confidence
    assert tractable.public_confidence == 0.78

    high_fit = _opportunity("opp_a_high_fit", user_fit=0.95)
    low_fit = _opportunity("opp_z_low_fit", user_fit=0.05)
    fit_order = rank_opportunities((low_fit, high_fit), now=NOW)
    assert [item.opportunity_id for item in fit_order] == [
        "opp_a_high_fit",
        "opp_z_low_fit",
    ]


def test_action_compiler_emits_bounded_policy_class_and_rejects_expiry() -> None:
    opportunity = _opportunity("opp_action")
    action = compile_action(
        opportunity,
        action_type="research",
        objective="Determine whether intervention metrics predict downstream adoption.",
        budget=ActionBudget(max_minutes=90, max_cost_usd=0, max_external_calls=4),
        success_criteria=("Find two independent adoption measurements.",),
        failure_criteria=("Stop after four queries without a new independence group.",),
        details={
            "missing_evidence": ["independent adoption measurements"],
            "query_plan": ["Search official lab release notes and repositories."],
            "stop_condition": "Stop at two independent measurements or four exhausted queries.",
        },
        privacy_scope="public",
        access_class=ActionAccessClass.PUBLIC_OPEN,
        now=NOW,
    )

    assert action.status == "queued"
    assert action.approval_policy == "auto_queue_public_low_risk"
    assert action.expected_information_gain == opportunity.expected_information_gain
    assert action.success_criteria and action.failure_criteria
    assert action.expires_at == opportunity.expires_at

    paid = compile_action(
        opportunity,
        action_type="build",
        objective="Build a measured intervention-evaluation fixture.",
        budget=ActionBudget(max_minutes=120, max_cost_usd=25, max_external_calls=1),
        success_criteria=("The declared metric is reproducible.",),
        failure_criteria=("The baseline cannot be reproduced within budget.",),
        details={
            "artifact": "intervention-evaluation fixture",
            "environment": "isolated local worktree",
            "test_metric": "intervention consistency",
        },
        privacy_scope="public",
        access_class=ActionAccessClass.PUBLIC_OPEN,
        now=NOW,
    )
    assert paid.status == "awaiting_approval"
    assert paid.approval_policy == "human_approval_required"

    with pytest.raises(ValueError, match="expired opportunity"):
        compile_action(
            _opportunity("opp_old", expires_at=NOW - dt.timedelta(days=1)),
            action_type="monitor",
            objective="Watch an already expired signal.",
            budget=ActionBudget(max_minutes=10, max_cost_usd=0, max_external_calls=1),
            success_criteria=("Observe the trigger.",),
            failure_criteria=("Expiry arrives without the trigger.",),
            details={
                "trigger": "new release",
                "cadence": "daily",
                "sources": ["official release feed"],
            },
            now=NOW,
        )


def test_action_budget_and_required_details_fail_closed() -> None:
    with pytest.raises(ValueError, match="whole number"):
        ActionBudget(max_minutes=30.5, max_cost_usd=0, max_external_calls=1)
    with pytest.raises(ValueError, match="whole number"):
        ActionBudget(max_minutes=30, max_cost_usd=0, max_external_calls=1.5)

    with pytest.raises(ValueError, match="non-empty details"):
        compile_action(
            _opportunity("opp_empty_action"),
            action_type="research",
            objective="Run a bounded evidence search.",
            budget=ActionBudget(max_minutes=30, max_cost_usd=0, max_external_calls=2),
            success_criteria=("Find one independent source.",),
            failure_criteria=("Stop after two searches.",),
            details={
                "missing_evidence": [],
                "query_plan": [],
                "stop_condition": "   ",
            },
            now=NOW,
        )


def test_action_access_class_is_typed_and_unknown_fails_closed() -> None:
    common = {
        "opportunity": _opportunity("opp_access_class"),
        "action_type": "research",
        "objective": "Inspect one declared public source.",
        "budget": ActionBudget(max_minutes=20, max_cost_usd=0, max_external_calls=1),
        "success_criteria": ("Record one scoped observation.",),
        "failure_criteria": ("Stop after one attempt.",),
        "details": {
            "missing_evidence": ["one observation"],
            "query_plan": ["Inspect the declared source."],
            "stop_condition": "Stop after one bounded inspection.",
        },
        "privacy_scope": "public",
        "now": NOW,
    }

    unknown = compile_action(**common)  # type: ignore[arg-type]
    assert unknown.status == "awaiting_approval"

    with pytest.raises(TypeError, match="typed access_class"):
        compile_action(**common, access_class="public_open")  # type: ignore[arg-type]

    access_class = getattr(action_module, "ActionAccessClass")
    public = compile_action(
        **common,
        access_class=access_class.PUBLIC_OPEN,
    )  # type: ignore[arg-type]
    assert public.status == "queued"
    assert public.access_class is access_class.PUBLIC_OPEN

    private = compile_action(
        **{
            **common,
            "details": {
                **common["details"],  # type: ignore[dict-item]
                "browser": {"session_cookie": "required"},
            },
        },
        access_class=access_class.PUBLIC_OPEN,
    )  # type: ignore[arg-type]
    assert private.status == "awaiting_approval"
    assert private.access_class is access_class.PRIVATE_AUTHENTICATED


@pytest.mark.parametrize(
    ("flags", "extra_details", "expected_flag"),
    [
        ({"private_browser": True}, {}, "private_browser"),
        ({"login_required": True}, {}, "login_required"),
        ({"private_feed": True}, {}, "private_feed"),
        ({}, {"sources": ["private_feed"]}, "private_feed"),
        ({}, {"browser": {"login": True}}, "login_required"),
    ],
)
def test_private_browser_login_and_feed_actions_always_require_approval(
    flags: dict[str, bool],
    extra_details: dict[str, object],
    expected_flag: str,
) -> None:
    details = {
        "missing_evidence": ["private source observation"],
        "query_plan": ["Inspect the declared source."],
        "stop_condition": "Stop after one bounded inspection.",
        **extra_details,
    }

    action = compile_action(
        _opportunity("opp_private_action"),
        action_type="research",
        objective="Inspect a private source under approval.",
        budget=ActionBudget(max_minutes=20, max_cost_usd=0, max_external_calls=1),
        success_criteria=("Record one scoped observation.",),
        failure_criteria=("Stop if approval or login is unavailable.",),
        details=details,
        privacy_scope="public",
        access_class=ActionAccessClass.PUBLIC_OPEN,
        now=NOW,
        **flags,
    )

    assert action.status == "awaiting_approval"
    assert action.approval_policy == "human_approval_required"
    assert getattr(action, expected_flag) is True


def test_private_markers_anywhere_in_action_payload_fail_closed() -> None:
    action = compile_action(
        _opportunity("opp_private_payload"),
        action_type="research",
        objective="Inspect a login-required private feed.",
        budget=ActionBudget(max_minutes=20, max_cost_usd=0, max_external_calls=1),
        success_criteria=("Record one scoped observation.",),
        failure_criteria=("Stop after one attempt.",),
        details={
            "missing_evidence": ["one observation"],
            "query_plan": ["Inspect the declared source."],
            "stop_condition": "Stop after one bounded inspection.",
        },
        privacy_scope="public",
        access_class=ActionAccessClass.PUBLIC_OPEN,
        now=NOW,
    )

    assert action.login_required is True
    assert action.private_feed is True
    assert action.status == "awaiting_approval"
    with pytest.raises(ValueError, match="human approval"):
        replace(
            action,
            approval_policy="auto_queue_public_low_risk",
            status="queued",
        )


def test_policy_config_declares_gates_types_and_approval_boundaries() -> None:
    repo = Path(__file__).resolve().parents[2]
    policy = load_data(repo / "config" / "foresight-policy.yaml")

    assert policy["schema_version"] == 1
    assert policy["trajectory"]["windows_days"] == [30, 90, 150]
    assert policy["convergence"]["minimum_independent_branches"] == 3
    assert set(policy["opportunities"]["types"]) >= {
        "research",
        "experiment",
        "build",
        "learning",
        "competition",
        "developer_benefit",
        "market_finance",
        "monitoring",
    }
    assert "spending" in policy["actions"]["approval_required_for"]
    assert policy["actions"]["auto_queue_access_class"] == "public_open"
    assert set(policy["actions"]["access_classes"]) == {
        "public_open",
        "private_authenticated",
        "local_private",
        "paid_external",
        "unknown",
    }
    assert {"private_browser", "login_required", "private_feed"} <= set(
        policy["actions"]["approval_required_for"]
    )
