from __future__ import annotations

import hashlib
import json
from typing import Iterable

from getinfo.harness.contracts import (
    ContextBudget,
    ContextChunk,
    ContextEnvelope,
    ContextReceipt,
    Observation,
    TaskNode,
    TOKEN_ESTIMATOR,
)


def _digest(value: object) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class ContextAllocator:
    """Deterministically selects dossier evidence; it never asks workers to self-scope."""

    def allocate(
        self,
        *,
        task: TaskNode,
        observations: Iterable[Observation],
        budget: ContextBudget,
        sequence_no: int,
    ) -> ContextEnvelope:
        if sequence_no < 0:
            raise ValueError("sequence_no cannot be negative")
        scoped = [
            item
            for item in observations
            if item.dossier_id == task.dossier_id
            and set(item.evidence_ids).issubset(task.evidence_ids)
        ]
        if not scoped:
            raise ValueError("no observations match task evidence scope")
        ordered = sorted(scoped, key=lambda item: (item.chunk_id, item.observation_id))
        chunks: list[ContextChunk] = []
        used_chars = 0
        used_tokens = 0
        for observation in ordered:
            chunk = observation.as_context_chunk()
            if len(chunks) >= budget.max_chunks:
                break
            if used_chars + chunk.char_count > budget.max_chars:
                continue
            if budget.max_tokens is not None and used_tokens + chunk.estimated_tokens > budget.max_tokens:
                continue
            chunks.append(chunk)
            used_chars += chunk.char_count
            used_tokens += chunk.estimated_tokens
        if not chunks:
            raise ValueError("no scoped observations fit context budget")
        evidence_ids = tuple(
            sorted({evidence_id for chunk in chunks for evidence_id in chunk.evidence_ids})
        )
        rules = (
            "dossier_id_exact",
            "task_evidence_ids_only",
            "chunk_id_ascending",
            f"max_chars={budget.max_chars}",
            f"max_chunks={budget.max_chunks}",
            f"max_tokens={budget.max_tokens}",
            f"token_estimator={TOKEN_ESTIMATOR}",
        )
        context_id = "ctx_" + _digest(
            {
                "dossier_id": task.dossier_id,
                "task_id": task.task_id,
                "sequence_no": sequence_no,
                "evidence_ids": evidence_ids,
                "chunk_bindings": [
                    {
                        "chunk_id": chunk.chunk_id,
                        "content_sha256": chunk.content_sha256,
                        "source_ref": chunk.source_ref,
                        "observation_id": chunk.observation_id,
                    }
                    for chunk in chunks
                ],
                "rules": rules,
            }
        )[:24]
        receipt = ContextReceipt(
            context_id=context_id,
            dossier_id=task.dossier_id,
            task_id=task.task_id,
            sequence_no=sequence_no,
            evidence_ids=evidence_ids,
            chunk_ids=tuple(chunk.chunk_id for chunk in chunks),
            rules_sha256=_digest(rules),
            chunk_content_sha256s=tuple(chunk.content_sha256 for chunk in chunks),
            source_refs=tuple(chunk.source_ref for chunk in chunks),
            observation_ids=tuple(chunk.observation_id for chunk in chunks),
            max_tokens=budget.max_tokens,
            token_estimator=TOKEN_ESTIMATOR,
        )
        return ContextEnvelope(
            context_id=context_id,
            dossier_id=task.dossier_id,
            task_id=task.task_id,
            sequence_no=sequence_no,
            evidence_ids=evidence_ids,
            chunks=tuple(chunks),
            budget=budget,
            allocation_rules=rules,
            receipt=receipt,
        )
