from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Mapping

from getinfo.investigation.evidence_gain import EvidenceSet


ALLOWED_INVESTIGATION_CHILD_TASK_TYPES = frozenset(
    {
        "adjacent_topic_search",
        "author_knowledge_backfill",
        "contextual_backfill",
        "cross_source_validation",
        "deadline_opportunity_monitor",
        "experiment_blueprint_repair",
        "expert_corpus_backfill",
        "finance_policy_backfill",
        "forecast_watchpoint_repair",
        "github_implementation_search",
        "lab_strategy_backfill",
        "market_policy_backfill",
        "method_transfer_repair",
        "methodology_backfill",
        "neuron_cross_domain_deepening",
        "neuron_gap_deepening",
        "opportunity_search",
        "paper_fulltext_backfill",
        "paper_lineage_backfill",
        "paper_lineage_search",
        "people_graph_backfill",
        "person_article_backfill",
        "private_browser_followup",
        "record_insight_repair",
        "reproduction_probe",
        "research_invention_repair",
        "source_document_backfill",
        "source_document_reread",
        "source_universe_gap_expansion",
        "source_universe_search",
    }
)
_PRIVACY_RANK = {
    "public": 0,
    "public_or_private_prior": 1,
    "private_personalized": 2,
    "private_local": 3,
    "private": 3,
    "restricted": 4,
}


def _unique(values: tuple[str, ...] | list[str]) -> tuple[str, ...]:
    seen: set[str] = set()
    output: list[str] = []
    for value in values:
        normalized = " ".join(str(value).split()).strip()
        key = normalized.casefold()
        if normalized and key not in seen:
            seen.add(key)
            output.append(normalized)
    return tuple(output)


def _digest(value: object) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class InvestigationPlan:
    plan_id: str
    round_index: int
    questions: tuple[str, ...]
    target_gap_ids: tuple[str, ...]
    contradiction_ids: tuple[str, ...]
    prior_question_digests: tuple[str, ...]

    def __post_init__(self) -> None:
        if not self.plan_id.strip():
            raise ValueError("investigation plan id is required")
        if self.round_index < 0:
            raise ValueError("round index cannot be negative")
        questions = _unique(list(self.questions))
        if not questions:
            raise ValueError("investigation plan requires bounded questions")
        object.__setattr__(self, "questions", questions)
        object.__setattr__(self, "target_gap_ids", tuple(sorted(set(self.target_gap_ids))))
        object.__setattr__(self, "contradiction_ids", tuple(sorted(set(self.contradiction_ids))))
        object.__setattr__(
            self, "prior_question_digests", tuple(sorted(set(self.prior_question_digests)))
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "plan_id": self.plan_id,
            "round_index": self.round_index,
            "questions": list(self.questions),
            "target_gap_ids": list(self.target_gap_ids),
            "contradiction_ids": list(self.contradiction_ids),
            "prior_question_digests": list(self.prior_question_digests),
        }


@dataclass(frozen=True)
class InvestigationChildRequest:
    request_id: str
    dossier_id: str
    parent_task_id: str
    parent_topic_id: str
    task_type: str
    query: str
    rationale: str
    privacy_scope: str
    parent_privacy_scope: str
    evidence_ids: tuple[str, ...]
    parent_objective_sha256: str
    objective_scope: str = "parent"
    operation: str = "search"
    status: str = "candidate"

    def __post_init__(self) -> None:
        for value, name in (
            (self.request_id, "request_id"),
            (self.dossier_id, "dossier_id"),
            (self.parent_task_id, "parent_task_id"),
            (self.parent_topic_id, "parent_topic_id"),
            (self.task_type, "task_type"),
            (self.query, "query"),
            (self.rationale, "rationale"),
            (self.privacy_scope, "privacy_scope"),
            (self.parent_privacy_scope, "parent_privacy_scope"),
        ):
            if not str(value).strip():
                raise ValueError(f"{name} is required")
        if self.task_type not in ALLOWED_INVESTIGATION_CHILD_TASK_TYPES:
            raise ValueError("child task type is outside the governed investigation scope")
        query = " ".join(self.query.split())
        if not query or len(query) > 240 or "\n" in self.query or "\r" in self.query:
            raise ValueError("child query must be one line and at most 240 characters")
        if self.objective_scope != "parent" or self.operation != "search":
            raise ValueError("child request is outside the parent search scope")
        if len(self.parent_objective_sha256) != 64:
            raise ValueError("child parent objective digest is invalid")
        evidence_ids = tuple(sorted({str(item) for item in self.evidence_ids if str(item)}))
        if not evidence_ids:
            raise ValueError("child request requires parent evidence IDs")
        parent_rank = _PRIVACY_RANK.get(self.parent_privacy_scope)
        child_rank = _PRIVACY_RANK.get(self.privacy_scope)
        if parent_rank is None or child_rank is None:
            if self.privacy_scope != self.parent_privacy_scope:
                raise ValueError("unknown privacy scopes cannot be changed by a child task")
        elif child_rank < parent_rank:
            raise ValueError("child privacy scope cannot be less restrictive than parent")
        expected_status = "queued" if self.privacy_scope == "public" else "candidate"
        if self.status != expected_status:
            raise ValueError("child status is incompatible with its privacy scope")
        object.__setattr__(self, "query", query)
        object.__setattr__(self, "evidence_ids", evidence_ids)

    @classmethod
    def from_model_task(
        cls,
        raw: Mapping[str, object],
        *,
        dossier_id: str,
        parent_task_id: str,
        parent_topic_id: str,
        parent_objective: str,
        parent_privacy_scope: str,
        parent_evidence_ids: tuple[str, ...],
    ) -> "InvestigationChildRequest":
        task_type = str(raw.get("task_type") or "").strip()
        query = str(raw.get("query") or "").strip()
        privacy_scope = str(raw.get("privacy_scope") or parent_privacy_scope).strip()
        status = "queued" if privacy_scope == "public" else "candidate"
        request_id = "child_request_" + _digest(
            {
                "dossier_id": dossier_id,
                "parent_task_id": parent_task_id,
                "task_type": task_type,
                "query": query,
                "privacy_scope": privacy_scope,
                "evidence_ids": parent_evidence_ids,
            }
        )[:20]
        return cls(
            request_id=request_id,
            dossier_id=dossier_id,
            parent_task_id=parent_task_id,
            parent_topic_id=parent_topic_id,
            task_type=task_type,
            query=query,
            rationale=str(raw.get("rationale") or "Bounded child investigation.").strip(),
            privacy_scope=privacy_scope,
            parent_privacy_scope=parent_privacy_scope,
            evidence_ids=parent_evidence_ids,
            parent_objective_sha256=hashlib.sha256(
                parent_objective.encode("utf-8")
            ).hexdigest(),
            status=status,
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "request_id": self.request_id,
            "dossier_id": self.dossier_id,
            "parent_task_id": self.parent_task_id,
            "parent_topic_id": self.parent_topic_id,
            "task_type": self.task_type,
            "query": self.query,
            "rationale": self.rationale,
            "privacy_scope": self.privacy_scope,
            "parent_privacy_scope": self.parent_privacy_scope,
            "evidence_ids": list(self.evidence_ids),
            "parent_objective_sha256": self.parent_objective_sha256,
            "objective_scope": self.objective_scope,
            "operation": self.operation,
            "status": self.status,
        }


class QuestionPlanner:
    """Build bounded next questions from serialized evidence needs.

    The planner is intentionally deterministic. Semantic question generation belongs
    to the governed critic; this class keeps the next round scoped to its contract.
    """

    def __init__(self, *, max_questions_per_round: int = 4) -> None:
        if max_questions_per_round < 1:
            raise ValueError("max questions per round must be positive")
        self.max_questions_per_round = max_questions_per_round

    def plan(
        self,
        *,
        contract_id: str,
        dossier_id: str,
        round_index: int,
        evidence: EvidenceSet,
        initial_questions: tuple[str, ...],
        suggested_questions: tuple[str, ...] = (),
        prior_questions: tuple[str, ...] = (),
    ) -> InvestigationPlan:
        candidates: list[str] = list(suggested_questions)
        candidates.extend(
            f"Resolve the critical evidence gap: {gap}."
            for gap in evidence.critical_gaps
        )
        candidates.extend(
            f"Resolve or bound the contradiction {item.contradiction_id}: {item.proposition}"
            for item in evidence.contradictions
            if not item.resolved
        )
        candidates.extend(initial_questions)
        questions = _unique(candidates)[: self.max_questions_per_round]
        if not questions:
            questions = ("Test the central claim against a new independent source family.",)
        plan_id = "plan_" + _digest(
            {
                "contract_id": contract_id,
                "dossier_id": dossier_id,
                "round_index": round_index,
                "evidence_anchor": evidence.anchor_sha256,
                "questions": questions,
            }
        )[:20]
        return InvestigationPlan(
            plan_id=plan_id,
            round_index=round_index,
            questions=questions,
            target_gap_ids=evidence.critical_gaps,
            contradiction_ids=evidence.unresolved_contradiction_ids,
            prior_question_digests=tuple(
                _digest(" ".join(question.split()).casefold())
                for question in prior_questions
            ),
        )
