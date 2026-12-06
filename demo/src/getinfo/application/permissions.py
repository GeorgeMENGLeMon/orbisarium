from __future__ import annotations

import hashlib
import json
import secrets
from dataclasses import dataclass
from enum import StrEnum


class Permission(StrEnum):
    AUTO = "AUTO"
    AUTO_WITH_LIMITS = "AUTO_WITH_LIMITS"
    REQUIRES_APPROVAL = "REQUIRES_APPROVAL"
    ALWAYS_REQUIRES_APPROVAL = "ALWAYS_REQUIRES_APPROVAL"


class ApprovalRequired(PermissionError):
    pass


def digest(value: dict) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()


@dataclass(frozen=True)
class ApprovalGrant:
    token: str
    proposal_id: str
    payload_hash: str
    reviewer: str
    operation: str
    context_hash: str


class ApprovalAuthority:
    """Trusted host capability, never serialized to the model or exposed as a tool."""

    def __init__(self) -> None:
        self._grants: dict[str, ApprovalGrant] = {}

    def grant(self, proposal: dict, *, reviewer: str, operation: str = "commit_proposal",
              context: dict | None = None) -> ApprovalGrant:
        if not reviewer.strip() or proposal["state"] != "pending_approval":
            raise ApprovalRequired("named reviewer and pending proposal required")
        if operation not in {"commit_proposal", "verify_candidate_change"}:
            raise ApprovalRequired("unknown approval operation")
        grant = ApprovalGrant(secrets.token_urlsafe(32), proposal["id"], digest(proposal), reviewer,
                              operation, digest(context or {}))
        self._grants[grant.token] = grant
        return grant

    def require(self, proposal: dict, grant: ApprovalGrant | None, *, operation: str = "commit_proposal",
                context: dict | None = None) -> str:
        if (not isinstance(grant, ApprovalGrant) or self._grants.get(grant.token) != grant
                or grant.proposal_id != proposal["id"] or grant.payload_hash != digest(proposal)
                or grant.operation != operation or grant.context_hash != digest(context or {})):
            raise ApprovalRequired("host approval bound to this exact proposal, operation and payload required")
        return grant.reviewer

    def consume(self, grant: ApprovalGrant) -> None:
        self._grants.pop(grant.token, None)
