from __future__ import annotations

import hashlib
import json
import re
import uuid
from dataclasses import asdict, replace
from typing import Any

from getinfo.dossiers.models import (
    DossierClaim,
    DossierEvidence,
    DossierQuestion,
    DossierSnapshot,
    DossierStatus,
    ResearchDossier,
    ResearchReceipt,
)
from getinfo.dossiers.repository import DossierRepository
from getinfo.dossiers.state_machine import (
    InvalidDossierTransition,
    validate_completion,
    validate_transition,
)
from getinfo.utils import utc_now


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


def _stable_id(prefix: str, *parts: str) -> str:
    digest = hashlib.sha256("\0".join(parts).encode("utf-8")).hexdigest()[:32]
    return f"{prefix}_{digest}"


def _canonical_json(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


class DossierService:
    def __init__(
        self,
        repository: DossierRepository,
        *,
        actor_type: str = "system",
        actor_id: str = "dossier_service",
    ) -> None:
        self.repository = repository
        self.actor_type = actor_type
        self.actor_id = actor_id

    def _event(
        self,
        dossier_id: str,
        event_type: str,
        payload: dict[str, Any],
    ) -> None:
        self.repository.append_event(
            dossier_id,
            event_type=event_type,
            actor_type=self.actor_type,
            actor_id=self.actor_id,
            payload=payload,
        )

    def _validate_evidence_ids(
        self,
        dossier_id: str,
        evidence_ids: tuple[str, ...],
    ) -> None:
        if not evidence_ids:
            return
        known_ids = {
            item.evidence_id for item in self.repository.list_evidence(dossier_id)
        }
        unknown_ids = sorted(set(evidence_ids) - known_ids)
        if unknown_ids:
            raise ValueError(
                "unknown evidence ids for dossier: " + ", ".join(unknown_ids)
            )

    def create(
        self,
        *,
        slug: str,
        title: str,
        thesis: str,
        priority: str = "p1",
        privacy_scope: str = "private",
        primary_topic_id: str | None = None,
        maturity: str = "seed",
        raw: dict[str, Any] | None = None,
    ) -> ResearchDossier:
        normalized_slug = re.sub(r"[^a-z0-9]+", "-", slug.strip().lower()).strip("-")
        if not normalized_slug:
            raise ValueError("dossier slug cannot be empty")
        if not title.strip() or not thesis.strip():
            raise ValueError("dossier title and thesis are required")
        now = utc_now()
        dossier = ResearchDossier(
            id=_new_id("dossier"),
            slug=normalized_slug,
            title=title.strip(),
            thesis=thesis.strip(),
            status=DossierStatus.CANDIDATE,
            maturity=maturity,
            priority=priority,
            privacy_scope=privacy_scope,
            primary_topic_id=primary_topic_id,
            version=1,
            created_at=now,
            updated_at=now,
            raw=dict(raw or {}),
        )
        stored = self.repository.create(dossier)
        self._event(
            stored.id,
            "dossier.created",
            {"slug": stored.slug, "status": stored.status.value, "version": stored.version},
        )
        return stored

    def attach_evidence(
        self,
        dossier_id: str,
        *,
        evidence_id: str,
        evidence_type: str,
        ref_type: str,
        ref_id: str,
        relation_type: str,
        claim_type: str,
        confidence: float,
        privacy_scope: str,
        source_document_id: str | None = None,
        document_chunk_id: str | None = None,
        raw: dict[str, Any] | None = None,
    ) -> DossierEvidence:
        existing = self.repository.get_evidence_by_key(
            dossier_id,
            evidence_id,
            relation_type,
        )
        if existing is not None:
            return existing
        position = len(self.repository.list_evidence(dossier_id))
        evidence = DossierEvidence(
            id=_stable_id(
                "dossier_evidence",
                dossier_id,
                evidence_id,
                relation_type,
            ),
            dossier_id=dossier_id,
            evidence_id=evidence_id,
            evidence_type=evidence_type,
            ref_type=ref_type,
            ref_id=ref_id,
            source_document_id=source_document_id,
            document_chunk_id=document_chunk_id,
            relation_type=relation_type,
            claim_type=claim_type,
            confidence=max(0.0, min(1.0, float(confidence))),
            privacy_scope=privacy_scope,
            position=position,
            added_at=utc_now(),
            raw=dict(raw or {}),
        )
        stored = self.repository.add_evidence(evidence)
        self._event(
            dossier_id,
            "dossier.evidence_attached",
            {
                "evidence_id": stored.evidence_id,
                "relation_type": stored.relation_type,
                "claim_type": stored.claim_type,
            },
        )
        return stored

    def attach_evidence_batch(
        self,
        dossier_id: str,
        items: list[dict[str, Any]],
    ) -> int:
        if not items:
            return 0
        existing = self.repository.list_evidence(dossier_id)
        known_keys = {
            (item.evidence_id, item.relation_type) for item in existing
        }
        next_position = max((item.position for item in existing), default=-1) + 1
        pending: list[DossierEvidence] = []
        for item in items:
            evidence_id = str(item["evidence_id"])
            relation_type = str(item["relation_type"])
            key = (evidence_id, relation_type)
            if key in known_keys:
                continue
            known_keys.add(key)
            pending.append(
                DossierEvidence(
                    id=_stable_id(
                        "dossier_evidence",
                        dossier_id,
                        evidence_id,
                        relation_type,
                    ),
                    dossier_id=dossier_id,
                    evidence_id=evidence_id,
                    evidence_type=str(item["evidence_type"]),
                    ref_type=str(item["ref_type"]),
                    ref_id=str(item["ref_id"]),
                    source_document_id=(
                        str(item["source_document_id"])
                        if item.get("source_document_id") is not None
                        else None
                    ),
                    document_chunk_id=(
                        str(item["document_chunk_id"])
                        if item.get("document_chunk_id") is not None
                        else None
                    ),
                    relation_type=relation_type,
                    claim_type=str(item["claim_type"]),
                    confidence=max(0.0, min(1.0, float(item["confidence"]))),
                    privacy_scope=str(item["privacy_scope"]),
                    position=next_position + len(pending),
                    added_at=utc_now(),
                    raw=dict(item.get("raw") or {}),
                )
            )
        inserted_count = self.repository.add_evidence_batch(pending)
        if inserted_count:
            self._event(
                dossier_id,
                "dossier.evidence_batch_attached",
                {
                    "requested_count": len(items),
                    "inserted_count": inserted_count,
                },
            )
        return inserted_count

    def record_question(
        self,
        dossier_id: str,
        *,
        question_text: str,
        priority: str = "p1",
        parent_question_id: str | None = None,
        evidence_ids: tuple[str, ...] = (),
        raw: dict[str, Any] | None = None,
    ) -> DossierQuestion:
        if not question_text.strip():
            raise ValueError("question text is required")
        self._validate_evidence_ids(dossier_id, evidence_ids)
        depth = 0
        if parent_question_id:
            parents = {
                item.id: item for item in self.repository.list_questions(dossier_id)
            }
            if parent_question_id not in parents:
                raise ValueError("parent question is not part of this dossier")
            depth = parents[parent_question_id].depth + 1
        now = utc_now()
        question = DossierQuestion(
            id=_new_id("dossier_question"),
            dossier_id=dossier_id,
            parent_question_id=parent_question_id,
            question_text=question_text.strip(),
            status="open",
            priority=priority,
            depth=depth,
            answer_summary=None,
            evidence_ids=tuple(evidence_ids),
            version=1,
            created_at=now,
            updated_at=now,
            raw=dict(raw or {}),
        )
        stored = self.repository.add_question(question)
        self._event(
            dossier_id,
            "dossier.question_recorded",
            {"question_id": stored.id, "parent_question_id": stored.parent_question_id},
        )
        return stored

    def record_claim(
        self,
        dossier_id: str,
        *,
        statement: str,
        claim_type: str,
        confidence: float,
        evidence_ids: tuple[str, ...],
        question_id: str | None = None,
        contradiction_ids: tuple[str, ...] = (),
        status: str = "candidate",
        raw: dict[str, Any] | None = None,
    ) -> DossierClaim:
        if not statement.strip():
            raise ValueError("claim statement is required")
        if question_id and question_id not in {
            item.id for item in self.repository.list_questions(dossier_id)
        }:
            raise ValueError("claim question is not part of this dossier")
        self._validate_evidence_ids(dossier_id, evidence_ids)
        now = utc_now()
        claim = DossierClaim(
            id=_new_id("dossier_claim"),
            dossier_id=dossier_id,
            question_id=question_id,
            statement=statement.strip(),
            claim_type=claim_type,
            status=status,
            confidence=max(0.0, min(1.0, float(confidence))),
            evidence_ids=tuple(evidence_ids),
            contradiction_ids=tuple(contradiction_ids),
            version=1,
            created_at=now,
            updated_at=now,
            raw=dict(raw or {}),
        )
        stored = self.repository.add_claim(claim)
        self._event(
            dossier_id,
            "dossier.claim_recorded",
            {
                "claim_id": stored.id,
                "claim_type": stored.claim_type,
                "evidence_ids": list(stored.evidence_ids),
            },
        )
        return stored

    def transition(
        self,
        dossier_id: str,
        target_status: str | DossierStatus,
        *,
        research_receipt: ResearchReceipt | None = None,
        reason: str = "",
    ) -> ResearchDossier:
        current = self.repository.get(dossier_id)
        target = (
            target_status
            if isinstance(target_status, DossierStatus)
            else DossierStatus(target_status)
        )
        transition = validate_transition(current.status, target)
        if not transition.allowed:
            raise InvalidDossierTransition(transition.reason)
        completion = (
            validate_completion(research_receipt)
            if research_receipt is not None
            else None
        )
        if target == DossierStatus.RESEARCHED_VALIDATED:
            if research_receipt is None:
                raise InvalidDossierTransition(
                    "a valid research receipt is required for researched_validated"
                )
            assert completion is not None
            if not completion.allowed:
                raise InvalidDossierTransition(
                    "research receipt cannot validate completion: "
                    + ", ".join(completion.reasons)
                )
        now = utc_now()
        updated = self.repository.update(
            replace(
                current,
                status=target,
                version=current.version + 1,
                updated_at=now,
            ),
            expected_version=current.version,
        )
        payload: dict[str, Any] = {
            "source_status": current.status.value,
            "target_status": target.value,
            "reason": reason,
            "version": updated.version,
        }
        if research_receipt is not None:
            payload["research_receipt"] = asdict(research_receipt)
            assert completion is not None
            payload["completion_reasons"] = list(completion.reasons)
            payload["completion_target_status"] = completion.target_status.value
        self._event(dossier_id, "dossier.transitioned", payload)
        return updated

    def complete_research(
        self,
        dossier_id: str,
        receipt: ResearchReceipt,
    ) -> ResearchDossier:
        decision = validate_completion(receipt)
        return self.transition(
            dossier_id,
            decision.target_status,
            research_receipt=receipt,
            reason="completion receipt evaluated",
        )

    def snapshot(
        self,
        dossier_id: str,
        *,
        extensions: dict[str, Any] | None = None,
    ) -> DossierSnapshot:
        dossier = self.repository.get(dossier_id)
        events = self.repository.list_events(dossier_id)
        evidence = self.repository.list_evidence(dossier_id)
        snapshot_data = {
            "dossier": asdict(dossier),
            "evidence": self.repository.freeze_evidence_for_snapshot(evidence),
            "questions": [asdict(item) for item in self.repository.list_questions(dossier_id)],
            "claims": [asdict(item) for item in self.repository.list_claims(dossier_id)],
            "hypotheses": [
                asdict(item) for item in self.repository.list_hypotheses(dossier_id)
            ],
            "forecasts": [
                asdict(item) for item in self.repository.list_forecasts(dossier_id)
            ],
            "actions": [
                asdict(item) for item in self.repository.list_actions(dossier_id)
            ],
            "events": [asdict(item) for item in events],
        }
        for key, value in (extensions or {}).items():
            if key in snapshot_data:
                raise ValueError(f"snapshot extension cannot replace core field: {key}")
            snapshot_data[key] = value
        canonical = _canonical_json(snapshot_data)
        canonical_snapshot = json.loads(canonical)
        content_sha256 = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        event_sequence_no = events[-1].sequence_no if events else 0
        snapshot = DossierSnapshot(
            id=_stable_id(
                "dossier_snapshot",
                dossier.id,
                str(dossier.version),
                content_sha256,
            ),
            dossier_id=dossier.id,
            dossier_version=dossier.version,
            event_sequence_no=event_sequence_no,
            snapshot=canonical_snapshot,
            content_sha256=content_sha256,
            created_at=utc_now(),
        )
        return self.repository.store_snapshot(snapshot)
