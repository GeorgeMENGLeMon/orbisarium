from __future__ import annotations

from collections.abc import Iterable

from getinfo.multimodal.models import (
    GeneratedMediaAsset,
    GeneratedMediaIntent,
    ReviewContextBinding,
)


def assert_no_generated_evidence(
    evidence_ids: Iterable[str],
    assets: Iterable[GeneratedMediaAsset],
) -> None:
    generated_ids = {asset.asset_id for asset in assets}
    forbidden = generated_ids.intersection(evidence_ids)
    if forbidden:
        raise ValueError(
            f"generated media cannot be an evidence source: {sorted(forbidden)}"
        )


def validate_generated_media_batch(
    intent: GeneratedMediaIntent,
    assets: tuple[GeneratedMediaAsset, ...],
    context: ReviewContextBinding,
) -> None:
    intent.verify_integrity()
    context.verify_integrity()
    if intent.artifact_id != context.artifact_id:
        raise ValueError("generated media intent belongs to another artifact")
    if intent.context_binding_sha256 != context.binding_sha256:
        raise ValueError("generated media intent has a stale context binding")
    if not set(intent.input_evidence_ids).issubset(context.evidence_ids):
        raise ValueError("generated media intent cites evidence outside the context")
    if len(assets) != intent.requested_candidates:
        raise ValueError(
            "generated candidate count does not match requested candidate count"
        )
    asset_ids = tuple(asset.asset_id for asset in assets)
    if len(set(asset_ids)) != len(asset_ids):
        raise ValueError("generated media candidate IDs must be unique")
    for asset in assets:
        asset.verify_integrity()
        if asset.intent_sha256 != intent.intent_sha256:
            raise ValueError("generated media candidate belongs to another intent")
        if asset.version != intent.version:
            raise ValueError("generated media candidate version does not match intent")
        if asset.media_type != intent.media_type:
            raise ValueError("generated media candidate media type does not match intent")
        if asset.input_evidence_ids != intent.input_evidence_ids:
            raise ValueError("generated media candidate changed its evidence binding")
        if (
            asset.artifact_role != "explanation_only"
            or asset.establishes_facts
            or asset.can_be_evidence
        ):
            raise ValueError("generated media provenance is not explanation-only")


__all__ = [
    "assert_no_generated_evidence",
    "validate_generated_media_batch",
]
