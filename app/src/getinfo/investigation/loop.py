from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Callable, Protocol

from filelock import FileLock

from getinfo.investigation.evidence_gain import (
    EvidenceClaim,
    EvidenceContradiction,
    EvidenceGain,
    EvidenceSet,
    calculate_evidence_gain,
    merge_evidence_sets,
)
from getinfo.investigation.planner import InvestigationPlan, QuestionPlanner
from getinfo.investigation.synthesis import (
    GovernedStageReceipt,
    bounded_negative_covered_gaps,
    evaluate_completion,
    stage_failure_status,
)


TERMINAL_INVESTIGATION_STATUSES = {
    "completed_validated",
    "completed_with_gaps",
    "blocked_missing_evidence",
    "blocked_model_unavailable",
    "blocked_tool_unavailable",
    "failed_quality_gate",
    "deferred_budget",
    "blocked_unknown_external_outcome",
}


def _unique(values: tuple[str, ...] | list[str]) -> tuple[str, ...]:
    return tuple(sorted({str(value).strip() for value in values if str(value).strip()}))


def _canonical_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _digest(value: object) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def _investigation_receipt_id(
    *,
    contract: "InvestigationContract",
    status: str,
    round_receipts: tuple["InvestigationRoundReceipt", ...] | list["InvestigationRoundReceipt"],
    evidence: EvidenceSet,
    stop_reason: str,
) -> str:
    return "investigation_" + _digest(
        {
            "contract_anchor": contract.anchor_sha256,
            "status": status,
            "rounds": [item.receipt_id for item in round_receipts],
            "evidence_anchor": evidence.anchor_sha256,
            "stop_reason": stop_reason,
        }
    )[:20]


@dataclass(frozen=True)
class InvestigationContract:
    contract_id: str
    dossier_id: str
    objective: str
    initial_questions: tuple[str, ...]
    minimum_independent_sources: int = 3
    minimum_verified_source_families: int | None = None
    zero_gain_patience: int = 2
    max_rounds_budget: int = 6
    max_wall_seconds: float = 900.0
    max_cost_usd: float = 10.0
    allow_noncritical_gaps: bool = False
    allow_bounded_negative_findings: bool = False

    def __post_init__(self) -> None:
        for value, name in (
            (self.contract_id, "contract_id"),
            (self.dossier_id, "dossier_id"),
            (self.objective, "objective"),
        ):
            if not str(value).strip():
                raise ValueError(f"{name} is required")
        questions = _unique(self.initial_questions)
        if not questions:
            raise ValueError("investigation contract requires an initial question")
        if self.minimum_independent_sources < 1:
            raise ValueError("minimum independent sources must be positive")
        minimum_families = (
            self.minimum_independent_sources
            if self.minimum_verified_source_families is None
            else self.minimum_verified_source_families
        )
        if minimum_families < 1:
            raise ValueError("minimum verified source families must be positive")
        if self.zero_gain_patience < 1:
            raise ValueError("zero gain patience must be positive")
        if self.max_rounds_budget < 1:
            raise ValueError("round budget must be positive")
        if self.max_wall_seconds <= 0 or self.max_cost_usd < 0:
            raise ValueError("investigation budgets are invalid")
        object.__setattr__(self, "initial_questions", questions)
        object.__setattr__(self, "minimum_verified_source_families", minimum_families)

    @property
    def anchor_sha256(self) -> str:
        return _digest(asdict(self))

    def to_dict(self) -> dict[str, object]:
        return asdict(self)

    @classmethod
    def from_dict(cls, value: dict[str, object]) -> "InvestigationContract":
        return cls(
            contract_id=str(value["contract_id"]),
            dossier_id=str(value["dossier_id"]),
            objective=str(value["objective"]),
            initial_questions=tuple(str(item) for item in value.get("initial_questions", ())),
            minimum_independent_sources=int(value.get("minimum_independent_sources") or 0),
            minimum_verified_source_families=int(
                value.get("minimum_verified_source_families") or 0
            ),
            zero_gain_patience=int(value.get("zero_gain_patience") or 0),
            max_rounds_budget=int(value.get("max_rounds_budget") or 0),
            max_wall_seconds=float(value.get("max_wall_seconds") or 0),
            max_cost_usd=float(value.get("max_cost_usd") or 0),
            allow_noncritical_gaps=bool(value.get("allow_noncritical_gaps")),
            allow_bounded_negative_findings=bool(
                value.get("allow_bounded_negative_findings")
            ),
        )


@dataclass(frozen=True)
class InvestigationRoundOutcome:
    status: str
    evidence: EvidenceSet
    critic_receipt: GovernedStageReceipt
    next_questions: tuple[str, ...]
    converged: bool
    tool_receipts: tuple[GovernedStageReceipt, ...]
    model_receipts: tuple[GovernedStageReceipt, ...]
    child_task_ids: tuple[str, ...]
    cost_usd: float
    wall_seconds: float

    def __post_init__(self) -> None:
        if self.status not in {"completed", *TERMINAL_INVESTIGATION_STATUSES}:
            raise ValueError("investigation round status is invalid")
        if self.cost_usd < 0 or self.wall_seconds < 0:
            raise ValueError("investigation round budgets cannot be negative")
        if not isinstance(self.evidence, EvidenceSet):
            raise TypeError("investigation round evidence must be typed")
        if not isinstance(self.critic_receipt, GovernedStageReceipt):
            raise TypeError("investigation round requires a governed critic receipt")
        object.__setattr__(self, "next_questions", _unique(self.next_questions))
        object.__setattr__(self, "tool_receipts", tuple(self.tool_receipts))
        object.__setattr__(self, "model_receipts", tuple(self.model_receipts))
        object.__setattr__(self, "child_task_ids", _unique(self.child_task_ids))


@dataclass(frozen=True)
class InvestigationSynthesisOutcome:
    status: str
    receipt: GovernedStageReceipt
    final_claims: tuple[EvidenceClaim, ...]
    unresolved_gaps: tuple[str, ...]
    summary: str
    next_questions: tuple[str, ...]
    child_task_ids: tuple[str, ...]
    contradictions: tuple[EvidenceContradiction, ...] = ()

    def __post_init__(self) -> None:
        if self.status not in {"completed", *TERMINAL_INVESTIGATION_STATUSES}:
            raise ValueError("investigation synthesis status is invalid")
        if not isinstance(self.receipt, GovernedStageReceipt):
            raise TypeError("synthesis requires a governed receipt")
        object.__setattr__(self, "final_claims", tuple(self.final_claims))
        object.__setattr__(self, "unresolved_gaps", _unique(self.unresolved_gaps))
        object.__setattr__(self, "next_questions", _unique(self.next_questions))
        object.__setattr__(self, "child_task_ids", _unique(self.child_task_ids))
        if any(not isinstance(item, EvidenceContradiction) for item in self.contradictions):
            raise TypeError("synthesis contradictions must be typed")
        object.__setattr__(self, "contradictions", tuple(self.contradictions))


@dataclass(frozen=True)
class InvestigationRoundReceipt:
    receipt_id: str
    round_id: str
    round_index: int
    plan: InvestigationPlan
    tool_receipts: tuple[GovernedStageReceipt, ...]
    model_receipts: tuple[GovernedStageReceipt, ...]
    critic_receipt: GovernedStageReceipt
    before_evidence_anchor: str
    after_evidence_anchor: str
    evidence_gain: EvidenceGain
    evidence_after: EvidenceSet
    unresolved_gaps: tuple[str, ...]
    next_questions: tuple[str, ...]
    status: str
    cost_usd: float
    wall_seconds: float
    child_task_ids: tuple[str, ...]
    converged: bool

    def __post_init__(self) -> None:
        for value, name in (
            (self.receipt_id, "receipt_id"),
            (self.round_id, "round_id"),
            (self.before_evidence_anchor, "before_evidence_anchor"),
            (self.after_evidence_anchor, "after_evidence_anchor"),
            (self.status, "status"),
        ):
            if not str(value).strip():
                raise ValueError(f"{name} is required")
        if self.round_index < 0 or self.cost_usd < 0 or self.wall_seconds < 0:
            raise ValueError("round receipt contains an invalid numeric value")
        if self.after_evidence_anchor != self.evidence_after.anchor_sha256:
            raise ValueError("round receipt evidence anchor mismatch")
        if self.critic_receipt.context_receipt_sha256 != self.evidence_after.context_anchor:
            raise ValueError("critic receipt is not bound to the round evidence context")
        if self.critic_receipt.evidence_ids != self.evidence_after.evidence_ids:
            raise ValueError("critic receipt evidence IDs do not match signed context")
        object.__setattr__(self, "tool_receipts", tuple(self.tool_receipts))
        object.__setattr__(self, "model_receipts", tuple(self.model_receipts))
        object.__setattr__(self, "unresolved_gaps", _unique(self.unresolved_gaps))
        object.__setattr__(self, "next_questions", _unique(self.next_questions))
        object.__setattr__(self, "child_task_ids", _unique(self.child_task_ids))

    def to_dict(self) -> dict[str, object]:
        return {
            "receipt_id": self.receipt_id,
            "round_id": self.round_id,
            "round_index": self.round_index,
            "plan": self.plan.to_dict(),
            "tool_receipts": [item.to_dict() for item in self.tool_receipts],
            "model_receipts": [item.to_dict() for item in self.model_receipts],
            "critic_receipt": self.critic_receipt.to_dict(),
            "before_evidence_anchor": self.before_evidence_anchor,
            "after_evidence_anchor": self.after_evidence_anchor,
            "evidence_gain": self.evidence_gain.to_dict(),
            "evidence_after": self.evidence_after.to_dict(),
            "unresolved_gaps": list(self.unresolved_gaps),
            "next_questions": list(self.next_questions),
            "status": self.status,
            "cost_usd": self.cost_usd,
            "wall_seconds": self.wall_seconds,
            "child_task_ids": list(self.child_task_ids),
            "converged": self.converged,
        }

    @classmethod
    def from_dict(cls, value: dict[str, object]) -> "InvestigationRoundReceipt":
        plan_raw = value["plan"]
        if not isinstance(plan_raw, dict):
            raise ValueError("round receipt plan is invalid")
        plan = InvestigationPlan(
            plan_id=str(plan_raw["plan_id"]),
            round_index=int(plan_raw["round_index"]),
            questions=tuple(str(item) for item in plan_raw.get("questions", ())),
            target_gap_ids=tuple(str(item) for item in plan_raw.get("target_gap_ids", ())),
            contradiction_ids=tuple(str(item) for item in plan_raw.get("contradiction_ids", ())),
            prior_question_digests=tuple(
                str(item) for item in plan_raw.get("prior_question_digests", ())
            ),
        )
        return cls(
            receipt_id=str(value["receipt_id"]),
            round_id=str(value["round_id"]),
            round_index=int(value["round_index"]),
            plan=plan,
            tool_receipts=tuple(
                GovernedStageReceipt.from_dict(item)
                for item in value.get("tool_receipts", ())
                if isinstance(item, dict)
            ),
            model_receipts=tuple(
                GovernedStageReceipt.from_dict(item)
                for item in value.get("model_receipts", ())
                if isinstance(item, dict)
            ),
            critic_receipt=GovernedStageReceipt.from_dict(value["critic_receipt"]),
            before_evidence_anchor=str(value["before_evidence_anchor"]),
            after_evidence_anchor=str(value["after_evidence_anchor"]),
            evidence_gain=EvidenceGain.from_dict(value["evidence_gain"]),
            evidence_after=EvidenceSet.from_dict(value["evidence_after"]),
            unresolved_gaps=tuple(str(item) for item in value.get("unresolved_gaps", ())),
            next_questions=tuple(str(item) for item in value.get("next_questions", ())),
            status=str(value["status"]),
            cost_usd=float(value.get("cost_usd") or 0),
            wall_seconds=float(value.get("wall_seconds") or 0),
            child_task_ids=tuple(str(item) for item in value.get("child_task_ids", ())),
            converged=bool(value.get("converged")),
        )


@dataclass(frozen=True)
class InvestigationReceipt:
    receipt_id: str
    dossier_id: str
    contract_id: str
    status: str
    contract: InvestigationContract
    initial_evidence: EvidenceSet
    round_receipts: tuple[InvestigationRoundReceipt, ...]
    independent_source_count: int
    verified_source_family_count: int
    cumulative_evidence_gain: EvidenceGain
    synthesis_evidence_gain: EvidenceGain
    critic_receipt: GovernedStageReceipt | None
    synthesis_receipt: GovernedStageReceipt | None
    unresolved_gaps: tuple[str, ...]
    stop_reason: str
    completed_task_count: int
    final_evidence: EvidenceSet
    total_cost_usd: float
    total_wall_seconds: float
    journal_path: str
    receipt_hmac_sha256: str

    def __post_init__(self) -> None:
        if self.status not in TERMINAL_INVESTIGATION_STATUSES:
            raise ValueError("investigation receipt status must be terminal")
        if self.completed_task_count not in {0, 1}:
            raise ValueError("investigation completion count must be zero or one")
        if self.completed_task_count and self.status not in {
            "completed_validated",
            "completed_with_gaps",
        }:
            raise ValueError("blocked investigation cannot count as completed")
        if self.independent_source_count != self.final_evidence.independent_source_count:
            raise ValueError("investigation source count does not match final evidence")
        if self.verified_source_family_count != self.final_evidence.verified_source_family_count:
            raise ValueError("investigation source-family count does not match final evidence")
        if self.contract.contract_id != self.contract_id or self.contract.dossier_id != self.dossier_id:
            raise ValueError("investigation receipt contract identity mismatch")
        if not self.journal_path.strip():
            raise ValueError("investigation receipt journal path is required")
        object.__setattr__(self, "round_receipts", tuple(self.round_receipts))
        object.__setattr__(self, "unresolved_gaps", _unique(self.unresolved_gaps))

    def to_dict(self) -> dict[str, object]:
        return {
            "receipt_id": self.receipt_id,
            "dossier_id": self.dossier_id,
            "contract_id": self.contract_id,
            "status": self.status,
            "contract": self.contract.to_dict(),
            "initial_evidence": self.initial_evidence.to_dict(),
            "round_receipts": [item.to_dict() for item in self.round_receipts],
            "independent_source_count": self.independent_source_count,
            "verified_source_family_count": self.verified_source_family_count,
            "cumulative_evidence_gain": self.cumulative_evidence_gain.to_dict(),
            "synthesis_evidence_gain": self.synthesis_evidence_gain.to_dict(),
            "critic_receipt": self.critic_receipt.to_dict() if self.critic_receipt else None,
            "synthesis_receipt": self.synthesis_receipt.to_dict() if self.synthesis_receipt else None,
            "unresolved_gaps": list(self.unresolved_gaps),
            "stop_reason": self.stop_reason,
            "completed_task_count": self.completed_task_count,
            "final_evidence": self.final_evidence.to_dict(),
            "total_cost_usd": self.total_cost_usd,
            "total_wall_seconds": self.total_wall_seconds,
            "journal_path": self.journal_path,
            "receipt_hmac_sha256": self.receipt_hmac_sha256,
        }

    def unsigned_dict(self) -> dict[str, object]:
        payload = self.to_dict()
        payload.pop("receipt_hmac_sha256", None)
        return payload

    def expected_hmac(self, integrity_key: bytes) -> str:
        return hmac.new(
            integrity_key,
            _canonical_json(self.unsigned_dict()).encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

    def verify_hmac(self, integrity_key: bytes) -> bool:
        return bool(self.receipt_hmac_sha256) and hmac.compare_digest(
            self.receipt_hmac_sha256, self.expected_hmac(integrity_key)
        )

    @classmethod
    def from_dict(cls, value: dict[str, object]) -> "InvestigationReceipt":
        return cls(
            receipt_id=str(value["receipt_id"]),
            dossier_id=str(value["dossier_id"]),
            contract_id=str(value["contract_id"]),
            status=str(value["status"]),
            contract=InvestigationContract.from_dict(value["contract"]),
            initial_evidence=EvidenceSet.from_dict(value["initial_evidence"]),
            round_receipts=tuple(
                InvestigationRoundReceipt.from_dict(item)
                for item in value.get("round_receipts", ())
                if isinstance(item, dict)
            ),
            independent_source_count=int(value["independent_source_count"]),
            verified_source_family_count=int(value["verified_source_family_count"]),
            cumulative_evidence_gain=EvidenceGain.from_dict(value["cumulative_evidence_gain"]),
            synthesis_evidence_gain=EvidenceGain.from_dict(value["synthesis_evidence_gain"]),
            critic_receipt=(
                GovernedStageReceipt.from_dict(value["critic_receipt"])
                if isinstance(value.get("critic_receipt"), dict)
                else None
            ),
            synthesis_receipt=(
                GovernedStageReceipt.from_dict(value["synthesis_receipt"])
                if isinstance(value.get("synthesis_receipt"), dict)
                else None
            ),
            unresolved_gaps=tuple(str(item) for item in value.get("unresolved_gaps", ())),
            stop_reason=str(value["stop_reason"]),
            completed_task_count=int(value["completed_task_count"]),
            final_evidence=EvidenceSet.from_dict(value["final_evidence"]),
            total_cost_usd=float(value.get("total_cost_usd") or 0),
            total_wall_seconds=float(value.get("total_wall_seconds") or 0),
            journal_path=str(value["journal_path"]),
            receipt_hmac_sha256=str(value["receipt_hmac_sha256"]),
        )


class InvestigationBackend(Protocol):
    def investigate_round(
        self,
        *,
        round_id: str,
        dossier_id: str,
        contract: InvestigationContract,
        plan: InvestigationPlan,
        evidence: EvidenceSet,
        remaining_wall_seconds: float,
        remaining_cost_usd: float,
    ) -> InvestigationRoundOutcome: ...

    def synthesize(
        self,
        *,
        synthesis_id: str,
        dossier_id: str,
        contract: InvestigationContract,
        evidence: EvidenceSet,
        round_receipts: tuple[InvestigationRoundReceipt, ...],
        remaining_wall_seconds: float,
        remaining_cost_usd: float,
    ) -> InvestigationSynthesisOutcome: ...


class _ReceiptJournal:
    def __init__(
        self,
        path: Path,
        *,
        contract_anchor: str,
        initial_evidence_anchor: str,
        integrity_key: bytes,
    ) -> None:
        self.path = path
        self.contract_anchor = contract_anchor
        self.initial_evidence_anchor = initial_evidence_anchor
        self.integrity_key = integrity_key
        self.lock = FileLock(str(path) + ".lock")
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def read(self) -> tuple[list[InvestigationRoundReceipt], InvestigationReceipt | None]:
        with self.lock:
            return self._read_unlocked()

    def _read_unlocked(self) -> tuple[list[InvestigationRoundReceipt], InvestigationReceipt | None]:
        if not self.path.exists():
            return [], None
        rows: list[dict[str, object]] = []
        previous = ""
        for sequence, line in enumerate(
            (
                line
                for line in self.path.read_text(encoding="utf-8").split("\n")
                if line.strip()
            ),
            1,
        ):
            row = json.loads(line)
            supplied = str(row.pop("event_hmac_sha256", ""))
            if (
                int(row.get("sequence_no") or 0) != sequence
                or str(row.get("previous_event_hmac_sha256") or "") != previous
                or not hmac.compare_digest(supplied, self._hmac(row))
            ):
                raise ValueError("investigation receipt journal HMAC mismatch")
            if row.get("contract_anchor") != self.contract_anchor:
                raise ValueError("investigation contract anchor mismatch")
            if row.get("initial_evidence_anchor") != self.initial_evidence_anchor:
                raise ValueError("investigation initial evidence anchor mismatch")
            row["event_hmac_sha256"] = supplied
            previous = supplied
            rows.append(row)
        rounds = [
            InvestigationRoundReceipt.from_dict(row["payload"])
            for row in rows
            if row.get("kind") == "round" and isinstance(row.get("payload"), dict)
        ]
        finals = [
            InvestigationReceipt.from_dict(row["payload"])
            for row in rows
            if row.get("kind") == "final" and isinstance(row.get("payload"), dict)
        ]
        return rounds, finals[-1] if finals else None

    def append(self, kind: str, payload: dict[str, object]) -> None:
        with self.lock:
            _, final = self._read_unlocked()
            if final is not None:
                raise ValueError("cannot append after terminal investigation receipt")
            existing_lines = (
                [
                    line
                    for line in self.path.read_text(encoding="utf-8").split("\n")
                    if line.strip()
                ]
                if self.path.exists()
                else []
            )
            previous = json.loads(existing_lines[-1])["event_hmac_sha256"] if existing_lines else ""
            row: dict[str, object] = {
                "sequence_no": len(existing_lines) + 1,
                "previous_event_hmac_sha256": previous,
                "contract_anchor": self.contract_anchor,
                "initial_evidence_anchor": self.initial_evidence_anchor,
                "kind": kind,
                "payload": payload,
            }
            row["event_hmac_sha256"] = self._hmac(row)
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(_canonical_json(row) + "\n")
                handle.flush()
                os.fsync(handle.fileno())

    def _hmac(self, value: object) -> str:
        return hmac.new(
            self.integrity_key,
            _canonical_json(value).encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()


class InvestigationLoop:
    def __init__(
        self,
        *,
        backend: InvestigationBackend,
        state_dir: str | Path,
        planner: QuestionPlanner | None = None,
        clock: Callable[[], float] | None = None,
        crash_hook: Callable[[str, str], None] | None = None,
        integrity_key: bytes | None = None,
    ) -> None:
        self.backend = backend
        self.state_dir = Path(state_dir)
        self.planner = planner or QuestionPlanner()
        self.clock = clock or time.monotonic
        self.crash_hook = crash_hook
        candidate = integrity_key or getattr(backend, "integrity_key", None)
        if candidate is None and os.environ.get("GETINFO_ENV", "").strip().lower() == "test":
            candidate = b"getinfo-task10-test-journal-key!!"
        if not isinstance(candidate, bytes) or len(candidate) < 32:
            raise ValueError("investigation integrity key must be at least 32 bytes")
        self.integrity_key = candidate

    def run(
        self,
        dossier_id: str,
        contract: InvestigationContract,
        *,
        initial_evidence: EvidenceSet,
    ) -> InvestigationReceipt:
        if dossier_id != contract.dossier_id:
            raise ValueError("investigation dossier does not match contract")
        journal_stem = "investigation-" + _digest(
            {"dossier_id": dossier_id, "contract_id": contract.contract_id}
        )[:20] + ".jsonl"
        legacy_path = self.state_dir / journal_stem
        evidence_versioned_path = self.state_dir / (
            journal_stem.removesuffix(".jsonl")
            + f"-{initial_evidence.anchor_sha256[:16]}.jsonl"
        )
        versioned_path = self.state_dir / (
            journal_stem.removesuffix(".jsonl")
            + f"-{contract.anchor_sha256[:16]}-{initial_evidence.anchor_sha256[:16]}.jsonl"
        )
        journal = _ReceiptJournal(
            versioned_path,
            contract_anchor=contract.anchor_sha256,
            initial_evidence_anchor=initial_evidence.anchor_sha256,
            integrity_key=self.integrity_key,
        )
        preloaded: tuple[list[InvestigationRoundReceipt], InvestigationReceipt | None] | None = None
        if not versioned_path.exists():
            for compatibility_path in (evidence_versioned_path, legacy_path):
                if not compatibility_path.exists():
                    continue
                compatibility_journal = _ReceiptJournal(
                    compatibility_path,
                    contract_anchor=contract.anchor_sha256,
                    initial_evidence_anchor=initial_evidence.anchor_sha256,
                    integrity_key=self.integrity_key,
                )
                try:
                    preloaded = compatibility_journal.read()
                except ValueError as exc:
                    if str(exc) not in {
                        "investigation contract anchor mismatch",
                        "investigation initial evidence anchor mismatch",
                    }:
                        raise
                    continue
                journal = compatibility_journal
                break
        round_receipts, final = preloaded if preloaded is not None else journal.read()
        if final is not None:
            return final

        evidence = round_receipts[-1].evidence_after if round_receipts else initial_evidence
        cumulative_gain = EvidenceGain()
        for item in round_receipts:
            cumulative_gain = cumulative_gain.combine(item.evidence_gain)
        total_cost = sum(item.cost_usd for item in round_receipts)
        total_wall = sum(item.wall_seconds for item in round_receipts)
        prior_questions = tuple(question for item in round_receipts for question in item.plan.questions)
        suggested_questions = round_receipts[-1].next_questions if round_receipts else ()
        zero_gain_rounds = 0
        for item in reversed(round_receipts):
            if item.evidence_gain.has_progress:
                break
            zero_gain_rounds += 1
        last_critic = round_receipts[-1].critic_receipt if round_receipts else None
        started = self.clock()

        for round_index in range(len(round_receipts), contract.max_rounds_budget):
            elapsed_session = max(0.0, self.clock() - started)
            remaining_wall = contract.max_wall_seconds - total_wall - elapsed_session
            remaining_cost = contract.max_cost_usd - total_cost
            if remaining_wall <= 0 or remaining_cost <= 0:
                return self._finalize(
                    journal,
                    initial_evidence,
                    contract,
                    round_receipts,
                    evidence,
                    cumulative_gain,
                    last_critic,
                    None,
                    "deferred_budget",
                    "wall_or_cost_budget_exhausted",
                    total_cost,
                    total_wall + elapsed_session,
                )

            plan = self.planner.plan(
                contract_id=contract.contract_id,
                dossier_id=dossier_id,
                round_index=round_index,
                evidence=evidence,
                initial_questions=contract.initial_questions,
                suggested_questions=suggested_questions,
                prior_questions=prior_questions,
            )
            round_id = "round_" + _digest(
                {
                    "contract_anchor": contract.anchor_sha256,
                    "round_index": round_index,
                    "before_evidence_anchor": evidence.anchor_sha256,
                    "plan_id": plan.plan_id,
                }
            )[:20]
            outcome = self.backend.investigate_round(
                round_id=round_id,
                dossier_id=dossier_id,
                contract=contract,
                plan=plan,
                evidence=evidence,
                remaining_wall_seconds=remaining_wall,
                remaining_cost_usd=remaining_cost,
            )
            self._crash("after_round_execution_before_persist", round_id)
            updated = merge_evidence_sets(evidence, outcome.evidence)
            unresolved_contradiction_gaps = tuple(
                f"contradiction:{item.contradiction_id}"
                for item in updated.contradictions
                if not item.resolved
            )
            gain = calculate_evidence_gain(evidence, updated)
            round_receipt = InvestigationRoundReceipt(
                receipt_id="receipt_" + _digest((round_id, updated.anchor_sha256, gain.to_dict()))[:20],
                round_id=round_id,
                round_index=round_index,
                plan=plan,
                tool_receipts=outcome.tool_receipts,
                model_receipts=outcome.model_receipts,
                critic_receipt=outcome.critic_receipt,
                before_evidence_anchor=evidence.anchor_sha256,
                after_evidence_anchor=updated.anchor_sha256,
                evidence_gain=gain,
                evidence_after=updated,
                unresolved_gaps=_unique(
                    [*updated.critical_gaps, *unresolved_contradiction_gaps]
                ),
                next_questions=outcome.next_questions,
                status=outcome.status,
                cost_usd=outcome.cost_usd,
                wall_seconds=outcome.wall_seconds,
                child_task_ids=outcome.child_task_ids,
                converged=outcome.converged,
            )
            journal.append("round", round_receipt.to_dict())
            round_receipts.append(round_receipt)
            evidence = updated
            last_critic = outcome.critic_receipt
            cumulative_gain = cumulative_gain.combine(gain)
            total_cost += outcome.cost_usd
            total_wall += outcome.wall_seconds
            prior_questions += plan.questions
            suggested_questions = outcome.next_questions

            if outcome.status != "completed":
                terminal = (
                    outcome.status
                    if outcome.status in TERMINAL_INVESTIGATION_STATUSES
                    else stage_failure_status(outcome.critic_receipt)
                )
                reason = (
                    "critic_or_model_unavailable"
                    if terminal == "blocked_model_unavailable"
                    else f"round_terminal:{terminal}"
                )
                return self._finalize(
                    journal,
                    initial_evidence,
                    contract,
                    round_receipts,
                    evidence,
                    cumulative_gain,
                    last_critic,
                    None,
                    terminal,
                    reason,
                    total_cost,
                    total_wall,
                )
            if not outcome.critic_receipt.successful:
                terminal = stage_failure_status(outcome.critic_receipt)
                return self._finalize(
                    journal,
                    initial_evidence,
                    contract,
                    round_receipts,
                    evidence,
                    cumulative_gain,
                    last_critic,
                    None,
                    terminal,
                    "critic_or_model_unavailable" if terminal == "blocked_model_unavailable" else "critic_quality_failure",
                    total_cost,
                    total_wall,
                )

            zero_gain_rounds = 0 if gain.has_progress else zero_gain_rounds + 1
            if zero_gain_rounds >= contract.zero_gain_patience:
                return self._finalize(
                    journal,
                    initial_evidence,
                    contract,
                    round_receipts,
                    evidence,
                    cumulative_gain,
                    last_critic,
                    None,
                    "blocked_missing_evidence",
                    "zero_gain_patience_exhausted",
                    total_cost,
                    total_wall,
                )

            if outcome.converged:
                unresolved_contradictions = tuple(
                    item for item in evidence.contradictions if not item.resolved
                )
                contradiction_blocks = any(
                    item.severity in {"high", "critical"}
                    for item in unresolved_contradictions
                ) or (bool(unresolved_contradictions) and not contract.allow_noncritical_gaps)
                bounded_negative_gaps = (
                    set(bounded_negative_covered_gaps(evidence.claims, evidence))
                    if contract.allow_bounded_negative_findings
                    else set()
                )
                unbounded_critical_gaps = tuple(
                    gap
                    for gap in evidence.critical_gaps
                    if gap not in bounded_negative_gaps
                )
                if unbounded_critical_gaps or contradiction_blocks:
                    return self._finalize(
                        journal,
                        initial_evidence,
                        contract,
                        round_receipts,
                        evidence,
                        cumulative_gain,
                        last_critic,
                        None,
                        "blocked_missing_evidence",
                        "critic_converged_with_critical_gaps",
                        total_cost,
                        total_wall,
                    )
                if evidence.independent_source_count < contract.minimum_independent_sources:
                    return self._finalize(
                        journal,
                        initial_evidence,
                        contract,
                        round_receipts,
                        evidence,
                        cumulative_gain,
                        last_critic,
                        None,
                        "blocked_missing_evidence",
                        "insufficient_independent_sources",
                        total_cost,
                        total_wall,
                    )
                if (
                    evidence.verified_source_family_count
                    < int(contract.minimum_verified_source_families or 0)
                ):
                    return self._finalize(
                        journal,
                        initial_evidence,
                        contract,
                        round_receipts,
                        evidence,
                        cumulative_gain,
                        last_critic,
                        None,
                        "blocked_missing_evidence",
                        "insufficient_verified_source_families",
                        total_cost,
                        total_wall,
                    )
                if not cumulative_gain.has_progress:
                    return self._finalize(
                        journal,
                        initial_evidence,
                        contract,
                        round_receipts,
                        evidence,
                        cumulative_gain,
                        last_critic,
                        None,
                        "blocked_missing_evidence",
                        "no_cumulative_evidence_gain",
                        total_cost,
                        total_wall,
                    )
                synthesis_id = "synthesis_" + _digest(
                    {
                        "contract_anchor": contract.anchor_sha256,
                        "evidence_anchor": evidence.anchor_sha256,
                        "round_receipts": [item.receipt_id for item in round_receipts],
                    }
                )[:20]
                synthesis = self.backend.synthesize(
                    synthesis_id=synthesis_id,
                    dossier_id=dossier_id,
                    contract=contract,
                    evidence=evidence,
                    round_receipts=tuple(round_receipts),
                    remaining_wall_seconds=max(0.0, contract.max_wall_seconds - total_wall),
                    remaining_cost_usd=max(0.0, contract.max_cost_usd - total_cost),
                )
                self._crash("after_synthesis_execution_before_persist", synthesis_id)
                claims_by_id = {claim.claim_id: claim for claim in evidence.claims}
                claims_by_id.update({claim.claim_id: claim for claim in synthesis.final_claims})
                contradictions_by_id = {
                    item.contradiction_id: item for item in evidence.contradictions
                }
                contradictions_by_id.update(
                    {item.contradiction_id: item for item in synthesis.contradictions}
                )
                final_evidence = EvidenceSet(
                    sources=evidence.sources,
                    claims=tuple(sorted(claims_by_id.values(), key=lambda item: item.claim_id)),
                    contradictions=tuple(
                        sorted(
                            contradictions_by_id.values(),
                            key=lambda item: item.contradiction_id,
                        )
                    ),
                    critical_gaps=_unique([*evidence.critical_gaps, *synthesis.unresolved_gaps]),
                    blackboard_anchor=evidence.blackboard_anchor,
                    # Final claims are emitted only inside the governed
                    # synthesis envelope. Bind the final evidence object to
                    # that signed context rather than retaining the prior
                    # critic-stage anchor.
                    context_anchor=(
                        synthesis.receipt.context_receipt_sha256
                        or evidence.context_anchor
                    ),
                )
                synthesis_gain = calculate_evidence_gain(evidence, final_evidence)
                # Synthesis is a governed interpretation of already captured
                # evidence. Its generated claims are audited separately but
                # never count as new investigation evidence gain.
                final_cumulative_gain = cumulative_gain
                claim_evidence_ids = _unique(
                    [
                        evidence_id
                        for claim in synthesis.final_claims
                        for evidence_id in claim.supporting_evidence_ids
                    ]
                )
                decision = evaluate_completion(
                    evidence=final_evidence,
                    cumulative_gain=final_cumulative_gain,
                    critic_receipt=last_critic,
                    synthesis_receipt=synthesis.receipt,
                    minimum_independent_sources=contract.minimum_independent_sources,
                    minimum_verified_source_families=int(
                        contract.minimum_verified_source_families or 0
                    ),
                    allow_noncritical_gaps=contract.allow_noncritical_gaps,
                    allow_bounded_negative_findings=(
                        contract.allow_bounded_negative_findings
                    ),
                    synthesis_claim_evidence_ids=claim_evidence_ids,
                    final_claims=synthesis.final_claims,
                )
                return self._finalize(
                    journal,
                    initial_evidence,
                    contract,
                    round_receipts,
                    final_evidence,
                    final_cumulative_gain,
                    last_critic,
                    synthesis.receipt,
                    decision.status,
                    "validated_convergence" if decision.status.startswith("completed") else ";".join(decision.reasons),
                    total_cost + synthesis.receipt.cost_usd,
                    total_wall,
                    synthesis_gain=synthesis_gain,
                )

        return self._finalize(
            journal,
            initial_evidence,
            contract,
            round_receipts,
            evidence,
            cumulative_gain,
            last_critic,
            None,
            "deferred_budget",
            "round_budget_exhausted",
            total_cost,
            total_wall,
        )

    def _finalize(
        self,
        journal: _ReceiptJournal,
        initial_evidence: EvidenceSet,
        contract: InvestigationContract,
        round_receipts: list[InvestigationRoundReceipt],
        evidence: EvidenceSet,
        cumulative_gain: EvidenceGain,
        critic_receipt: GovernedStageReceipt | None,
        synthesis_receipt: GovernedStageReceipt | None,
        status: str,
        stop_reason: str,
        total_cost: float,
        total_wall: float,
        *,
        synthesis_gain: EvidenceGain | None = None,
    ) -> InvestigationReceipt:
        unresolved = _unique(
            [
                *evidence.critical_gaps,
                *(
                    f"contradiction:{item.contradiction_id}"
                    for item in evidence.contradictions
                    if not item.resolved
                ),
            ]
        )
        receipt = InvestigationReceipt(
            receipt_id=_investigation_receipt_id(
                contract=contract,
                status=status,
                round_receipts=round_receipts,
                evidence=evidence,
                stop_reason=stop_reason,
            ),
            dossier_id=contract.dossier_id,
            contract_id=contract.contract_id,
            status=status,
            contract=contract,
            initial_evidence=initial_evidence,
            round_receipts=tuple(round_receipts),
            independent_source_count=evidence.independent_source_count,
            verified_source_family_count=evidence.verified_source_family_count,
            cumulative_evidence_gain=cumulative_gain,
            synthesis_evidence_gain=synthesis_gain or EvidenceGain(),
            critic_receipt=critic_receipt,
            synthesis_receipt=synthesis_receipt,
            unresolved_gaps=unresolved,
            stop_reason=stop_reason,
            completed_task_count=1 if status in {"completed_validated", "completed_with_gaps"} else 0,
            final_evidence=evidence,
            total_cost_usd=total_cost,
            total_wall_seconds=total_wall,
            journal_path=str(journal.path.resolve()),
            receipt_hmac_sha256="",
        )
        receipt = replace(
            receipt,
            receipt_hmac_sha256=receipt.expected_hmac(self.integrity_key),
        )
        journal.append("final", receipt.to_dict())
        return receipt

    def _crash(self, stage: str, receipt_id: str) -> None:
        if self.crash_hook is not None:
            self.crash_hook(stage, receipt_id)


def audit_investigation_receipt(
    receipt: InvestigationReceipt,
    *,
    integrity_key: bytes | None = None,
) -> tuple[str, ...]:
    """Recompute every completion-relevant value from typed receipt contents."""

    failures: list[str] = []
    if integrity_key is not None and not receipt.verify_hmac(integrity_key):
        failures.append("receipt_hmac_mismatch")
    if receipt.contract.contract_id != receipt.contract_id:
        failures.append("contract_id_mismatch")
    if receipt.contract.dossier_id != receipt.dossier_id:
        failures.append("dossier_id_mismatch")

    evidence = receipt.initial_evidence
    cumulative = EvidenceGain()
    for expected_index, round_receipt in enumerate(receipt.round_receipts):
        if round_receipt.round_index != expected_index:
            failures.append(f"round_index_mismatch:{expected_index}")
        if round_receipt.before_evidence_anchor != evidence.anchor_sha256:
            failures.append(f"round_before_anchor_mismatch:{expected_index}")
        recomputed = calculate_evidence_gain(evidence, round_receipt.evidence_after)
        if recomputed.to_dict() != round_receipt.evidence_gain.to_dict():
            failures.append(f"round_gain_mismatch:{expected_index}")
        if (
            round_receipt.critic_receipt.context_receipt_sha256
            != round_receipt.evidence_after.context_anchor
        ):
            failures.append(f"critic_context_mismatch:{expected_index}")
        if round_receipt.critic_receipt.evidence_ids != round_receipt.evidence_after.evidence_ids:
            failures.append(f"critic_evidence_ids_mismatch:{expected_index}")
        cumulative = cumulative.combine(recomputed)
        evidence = round_receipt.evidence_after

    if receipt.final_evidence.evidence_ids != evidence.evidence_ids:
        failures.append("synthesis_added_unsigned_source_evidence")
    if receipt.synthesis_receipt is None:
        if receipt.final_evidence.to_dict() != evidence.to_dict():
            failures.append("final_evidence_changed_without_synthesis")
        recomputed_synthesis_gain = EvidenceGain()
    else:
        recomputed_synthesis_gain = calculate_evidence_gain(
            evidence, receipt.final_evidence
        )
    if recomputed_synthesis_gain.to_dict() != receipt.synthesis_evidence_gain.to_dict():
        failures.append("synthesis_gain_mismatch")
    if cumulative.to_dict() != receipt.cumulative_evidence_gain.to_dict():
        failures.append("cumulative_gain_mismatch")
    if receipt.independent_source_count != receipt.final_evidence.independent_source_count:
        failures.append("independent_source_count_mismatch")
    if (
        receipt.verified_source_family_count
        != receipt.final_evidence.verified_source_family_count
    ):
        failures.append("verified_source_family_count_mismatch")

    expected_unresolved = _unique(
        [
            *receipt.final_evidence.critical_gaps,
            *(
                f"contradiction:{item.contradiction_id}"
                for item in receipt.final_evidence.contradictions
                if not item.resolved
            ),
        ]
    )
    if receipt.unresolved_gaps != expected_unresolved:
        failures.append("unresolved_gap_mismatch")
    expected_id = _investigation_receipt_id(
        contract=receipt.contract,
        status=receipt.status,
        round_receipts=receipt.round_receipts,
        evidence=receipt.final_evidence,
        stop_reason=receipt.stop_reason,
    )
    if receipt.receipt_id != expected_id:
        failures.append("receipt_id_mismatch")
    expected_cost = sum(item.cost_usd for item in receipt.round_receipts)
    if receipt.synthesis_receipt is not None:
        expected_cost += receipt.synthesis_receipt.cost_usd
    if abs(receipt.total_cost_usd - expected_cost) > 1e-9:
        failures.append("total_cost_mismatch")
    expected_wall = sum(item.wall_seconds for item in receipt.round_receipts)
    if receipt.total_wall_seconds + 1e-9 < expected_wall:
        failures.append("total_wall_below_round_receipts")

    if receipt.status in {"completed_validated", "completed_with_gaps"}:
        claim_evidence_ids = _unique(
            [
                evidence_id
                for claim in receipt.final_evidence.claims
                for evidence_id in claim.supporting_evidence_ids
            ]
        )
        decision = evaluate_completion(
            evidence=receipt.final_evidence,
            cumulative_gain=receipt.cumulative_evidence_gain,
            critic_receipt=receipt.critic_receipt,
            synthesis_receipt=receipt.synthesis_receipt,
            minimum_independent_sources=receipt.contract.minimum_independent_sources,
            minimum_verified_source_families=int(
                receipt.contract.minimum_verified_source_families or 0
            ),
            allow_noncritical_gaps=receipt.contract.allow_noncritical_gaps,
            allow_bounded_negative_findings=(
                receipt.contract.allow_bounded_negative_findings
            ),
            synthesis_claim_evidence_ids=claim_evidence_ids,
            final_claims=receipt.final_evidence.claims,
        )
        if decision.status != receipt.status:
            failures.append("completion_gate_recomputation_mismatch")
        if receipt.completed_task_count != 1:
            failures.append("completed_task_count_mismatch")
    elif receipt.completed_task_count != 0:
        failures.append("blocked_receipt_has_completed_task")
    return tuple(sorted(set(failures)))


def load_verified_investigation_journal(
    path: str | Path,
    *,
    integrity_key: bytes,
) -> InvestigationReceipt:
    journal_path = Path(path).expanduser().resolve()
    if not isinstance(integrity_key, bytes) or len(integrity_key) < 32:
        raise ValueError("investigation integrity key must be at least 32 bytes")
    if not journal_path.exists():
        raise ValueError("investigation receipt journal is missing")
    events = [
        json.loads(line)
        for line in journal_path.read_text(encoding="utf-8").split("\n")
        if line.strip()
    ]
    final_payloads = [
        event.get("payload")
        for event in events
        if event.get("kind") == "final" and isinstance(event.get("payload"), dict)
    ]
    if len(final_payloads) != 1:
        raise ValueError("investigation receipt journal requires one final receipt")
    candidate = InvestigationReceipt.from_dict(final_payloads[0])
    if Path(candidate.journal_path).expanduser().resolve() != journal_path:
        raise ValueError("investigation receipt journal path mismatch")
    journal = _ReceiptJournal(
        journal_path,
        contract_anchor=candidate.contract.anchor_sha256,
        initial_evidence_anchor=candidate.initial_evidence.anchor_sha256,
        integrity_key=integrity_key,
    )
    round_events, final = journal.read()
    if final is None:
        raise ValueError("investigation receipt journal has no final receipt")
    if [item.to_dict() for item in round_events] != [
        item.to_dict() for item in final.round_receipts
    ]:
        raise ValueError("investigation final receipt does not match round journal")
    failures = audit_investigation_receipt(final, integrity_key=integrity_key)
    if failures:
        raise ValueError("invalid investigation receipt: " + ";".join(failures))
    return final
