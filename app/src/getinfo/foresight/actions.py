from __future__ import annotations

import datetime as dt
import hashlib
import math
from dataclasses import dataclass
from enum import Enum
from types import MappingProxyType
from typing import Mapping

from getinfo.foresight.opportunities import OpportunityVector


ACTION_TYPES = {"research", "learning", "build", "experiment", "competition", "monitor"}
_REQUIRED_DETAILS = {
    "research": {"missing_evidence", "query_plan", "stop_condition"},
    "learning": {"prerequisites", "material_evidence_ids", "practice", "evaluation"},
    "build": {"artifact", "environment", "test_metric"},
    "experiment": {"artifact", "environment", "test_metric"},
    "competition": {"eligibility", "deadline", "submission_proof", "reminder"},
    "monitor": {"trigger", "cadence", "sources"},
}
_PRIVATE_BROWSER_MARKERS = {
    "authenticated_browser",
    "private_browser",
    "private_browsing",
    "private_session",
}
_LOGIN_MARKERS = {
    "authenticated_session",
    "authentication_required",
    "cookie",
    "cookies",
    "credentials_required",
    "logged_in",
    "login",
    "login_required",
    "requires_login",
    "session",
    "session_cookie",
}
_PRIVATE_FEED_MARKERS = {
    "private_channel",
    "private_feed",
    "private_source",
    "private_sources",
}
_LOCAL_PRIVATE_MARKERS = {
    "local_private",
    "local_secret",
    "private_local",
}


class ActionAccessClass(str, Enum):
    PUBLIC_OPEN = "public_open"
    PRIVATE_AUTHENTICATED = "private_authenticated"
    LOCAL_PRIVATE = "local_private"
    PAID_EXTERNAL = "paid_external"
    UNKNOWN = "unknown"


def _required(value: str, name: str) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise ValueError(f"{name} is required")
    return normalized


def _unique(values: object) -> tuple[str, ...]:
    if not isinstance(values, (list, tuple, set, frozenset)):
        values = () if values in (None, "") else (values,)
    return tuple(sorted({str(value).strip() for value in values if str(value).strip()}))


def _aware(value: dt.datetime, name: str) -> dt.datetime:
    if not isinstance(value, dt.datetime) or value.tzinfo is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value.astimezone(dt.UTC)


def _score(value: float, name: str) -> float:
    normalized = float(value)
    if not math.isfinite(normalized) or not 0 <= normalized <= 1:
        raise ValueError(f"{name} must be between 0 and 1")
    return normalized


def _whole_number(value: object, name: str, *, minimum: int) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a whole number")
    try:
        numeric = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a whole number") from exc
    if not math.isfinite(numeric) or not numeric.is_integer():
        raise ValueError(f"{name} must be a whole number")
    normalized = int(numeric)
    if normalized < minimum:
        comparison = "positive" if minimum == 1 else "nonnegative"
        raise ValueError(f"{name} must be {comparison}")
    return normalized


def _has_content(value: object) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, Mapping):
        return bool(value) and all(_has_content(item) for item in value.values())
    if isinstance(value, (list, tuple, set, frozenset)):
        return bool(value) and all(_has_content(item) for item in value)
    if isinstance(value, float):
        return math.isfinite(value)
    return True


def _freeze(value: object) -> object:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Mapping):
        return MappingProxyType({str(key): _freeze(item) for key, item in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(item) for item in value)
    raise ValueError("action details must be JSON-compatible")


def _marker(value: object) -> str:
    return "_".join(str(value).strip().lower().replace("-", " ").split())


def _private_access_flags(value: object, *, key: object = "") -> set[str]:
    flags: set[str] = set()
    marker = _marker(key)
    key_enabled = value is not False and value is not None and value != ""
    if key_enabled and marker in _PRIVATE_BROWSER_MARKERS:
        flags.add("private_browser")
    if key_enabled and marker in _LOGIN_MARKERS:
        flags.add("login_required")
    if key_enabled and marker in _PRIVATE_FEED_MARKERS:
        flags.add("private_feed")
    if key_enabled and marker in _LOCAL_PRIVATE_MARKERS:
        flags.add("local_private")

    if isinstance(value, Mapping):
        for child_key, child in value.items():
            flags.update(_private_access_flags(child, key=child_key))
    elif isinstance(value, (list, tuple, set, frozenset)):
        for child in value:
            flags.update(_private_access_flags(child))
    elif isinstance(value, str):
        text = _marker(value)
        if any(item in text for item in _PRIVATE_BROWSER_MARKERS):
            flags.add("private_browser")
        if any(item in text for item in _LOGIN_MARKERS):
            flags.add("login_required")
        if any(item in text for item in _PRIVATE_FEED_MARKERS):
            flags.add("private_feed")
        if any(item in text for item in _LOCAL_PRIVATE_MARKERS):
            flags.add("local_private")
    return flags


def _action_private_flags(
    *,
    objective: str,
    evidence_ids: object,
    source_ids: object,
    success_criteria: object,
    failure_criteria: object,
    details: object,
) -> set[str]:
    return _private_access_flags(
        {
            "objective": objective,
            "evidence_ids": evidence_ids,
            "source_ids": source_ids,
            "success_criteria": success_criteria,
            "failure_criteria": failure_criteria,
            "details": details,
        }
    )


def _boolean_flag(value: bool, name: str) -> bool:
    if not isinstance(value, bool):
        raise TypeError(f"{name} must be boolean")
    return value


def _digest(*values: object) -> str:
    payload = "\0".join(str(value) for value in values)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


@dataclass(frozen=True)
class ActionBudget:
    max_minutes: int
    max_cost_usd: float
    max_external_calls: int

    def __post_init__(self) -> None:
        if not math.isfinite(float(self.max_cost_usd)) or float(self.max_cost_usd) < 0:
            raise ValueError("action budget max_cost_usd cannot be negative")
        object.__setattr__(
            self,
            "max_minutes",
            _whole_number(self.max_minutes, "action budget max_minutes", minimum=1),
        )
        object.__setattr__(self, "max_cost_usd", float(self.max_cost_usd))
        object.__setattr__(
            self,
            "max_external_calls",
            _whole_number(
                self.max_external_calls,
                "action budget max_external_calls",
                minimum=0,
            ),
        )


@dataclass(frozen=True)
class CompiledAction:
    action_id: str
    opportunity_id: str
    action_type: str
    dossier_id: str
    evidence_ids: tuple[str, ...]
    source_ids: tuple[str, ...]
    objective: str
    expected_information_gain: float
    budget: ActionBudget
    success_criteria: tuple[str, ...]
    failure_criteria: tuple[str, ...]
    approval_policy: str
    status: str
    details: Mapping[str, object]
    expires_at: dt.datetime
    access_class: ActionAccessClass = ActionAccessClass.UNKNOWN
    private_browser: bool = False
    login_required: bool = False
    private_feed: bool = False

    def __post_init__(self) -> None:
        for value, name in (
            (self.action_id, "action_id"),
            (self.opportunity_id, "opportunity_id"),
            (self.dossier_id, "dossier_id"),
            (self.objective, "objective"),
        ):
            _required(value, name)
        if self.action_type not in ACTION_TYPES:
            raise ValueError("action_type is invalid")
        if self.approval_policy not in {
            "auto_queue_public_low_risk",
            "human_approval_required",
        }:
            raise ValueError("approval_policy is invalid")
        if self.status not in {"queued", "awaiting_approval"}:
            raise ValueError("compiled action status is invalid")
        if (self.approval_policy == "human_approval_required") != (
            self.status == "awaiting_approval"
        ):
            raise ValueError("compiled action status must match its approval policy")
        evidence_ids = _unique(self.evidence_ids)
        source_ids = _unique(self.source_ids)
        success = _unique(self.success_criteria)
        failure = _unique(self.failure_criteria)
        if not evidence_ids or not source_ids:
            raise ValueError("compiled action requires evidence and source identities")
        if not success or not failure:
            raise ValueError("compiled action requires success and failure criteria")
        if not isinstance(self.budget, ActionBudget):
            raise TypeError("compiled action budget must be typed")
        if not isinstance(self.access_class, ActionAccessClass):
            raise TypeError("compiled action requires a typed access_class")
        details = {str(key): value for key, value in self.details.items()}
        payload_flags = _action_private_flags(
            objective=self.objective,
            evidence_ids=evidence_ids,
            source_ids=source_ids,
            success_criteria=success,
            failure_criteria=failure,
            details=details,
        )
        private_browser = _boolean_flag(self.private_browser, "private_browser") or (
            "private_browser" in payload_flags
        )
        login_required = _boolean_flag(self.login_required, "login_required") or (
            "login_required" in payload_flags
        )
        private_feed = _boolean_flag(self.private_feed, "private_feed") or (
            "private_feed" in payload_flags
        )
        access_class = self.access_class
        if private_browser or login_required or private_feed:
            access_class = ActionAccessClass.PRIVATE_AUTHENTICATED
        elif "local_private" in payload_flags:
            access_class = ActionAccessClass.LOCAL_PRIVATE
        elif self.budget.max_cost_usd > 0 and access_class in {
            ActionAccessClass.PUBLIC_OPEN,
            ActionAccessClass.UNKNOWN,
        }:
            access_class = ActionAccessClass.PAID_EXTERNAL
        if access_class is not ActionAccessClass.PUBLIC_OPEN and (
            self.approval_policy != "human_approval_required"
            or self.status != "awaiting_approval"
        ):
            raise ValueError("non-public action access requires human approval")
        missing = sorted(_REQUIRED_DETAILS[self.action_type] - set(details))
        if missing:
            raise ValueError("compiled action is missing details: " + ",".join(missing))
        empty = sorted(
            key
            for key in _REQUIRED_DETAILS[self.action_type]
            if not _has_content(details[key])
        )
        if empty:
            raise ValueError("compiled action requires non-empty details: " + ",".join(empty))
        object.__setattr__(self, "evidence_ids", evidence_ids)
        object.__setattr__(self, "source_ids", source_ids)
        object.__setattr__(self, "success_criteria", success)
        object.__setattr__(self, "failure_criteria", failure)
        object.__setattr__(self, "expected_information_gain", _score(
            self.expected_information_gain, "expected_information_gain"
        ))
        object.__setattr__(self, "details", _freeze(details))
        object.__setattr__(self, "expires_at", _aware(self.expires_at, "expires_at"))
        object.__setattr__(self, "access_class", access_class)
        object.__setattr__(self, "private_browser", private_browser)
        object.__setattr__(self, "login_required", login_required)
        object.__setattr__(self, "private_feed", private_feed)


def compile_action(
    opportunity: OpportunityVector,
    *,
    action_type: str,
    objective: str,
    budget: ActionBudget,
    success_criteria: tuple[str, ...],
    failure_criteria: tuple[str, ...],
    details: Mapping[str, object],
    privacy_scope: str = "public",
    external_publish: bool = False,
    provider_activation: bool = False,
    destructive: bool = False,
    private_browser: bool = False,
    login_required: bool = False,
    private_feed: bool = False,
    access_class: ActionAccessClass = ActionAccessClass.UNKNOWN,
    now: dt.datetime,
) -> CompiledAction:
    if not isinstance(opportunity, OpportunityVector):
        raise TypeError("action compilation requires a typed opportunity")
    now = _aware(now, "compilation time")
    if opportunity.is_expired(now):
        raise ValueError("cannot compile an expired opportunity")
    if action_type not in ACTION_TYPES:
        raise ValueError("action_type is invalid")
    _required(privacy_scope, "privacy_scope")
    if not isinstance(access_class, ActionAccessClass):
        raise TypeError("action compilation requires a typed access_class")
    payload_flags = _action_private_flags(
        objective=objective,
        evidence_ids=opportunity.evidence_ids,
        source_ids=opportunity.source_ids,
        success_criteria=success_criteria,
        failure_criteria=failure_criteria,
        details=details,
    )
    private_browser = _boolean_flag(private_browser, "private_browser") or (
        "private_browser" in payload_flags
    )
    login_required = _boolean_flag(login_required, "login_required") or (
        "login_required" in payload_flags
    )
    private_feed = _boolean_flag(private_feed, "private_feed") or (
        "private_feed" in payload_flags
    )
    effective_access_class = access_class
    if private_browser or login_required or private_feed:
        effective_access_class = ActionAccessClass.PRIVATE_AUTHENTICATED
    elif "local_private" in payload_flags or privacy_scope != "public":
        effective_access_class = ActionAccessClass.LOCAL_PRIVATE
    elif budget.max_cost_usd > 0 and access_class in {
        ActionAccessClass.PUBLIC_OPEN,
        ActionAccessClass.UNKNOWN,
    }:
        effective_access_class = ActionAccessClass.PAID_EXTERNAL

    requires_approval = (
        effective_access_class is not ActionAccessClass.PUBLIC_OPEN
        or action_type not in {"research", "monitor"}
        or privacy_scope != "public"
        or budget.max_cost_usd > 0
        or external_publish
        or provider_activation
        or destructive
        or private_browser
        or login_required
        or private_feed
    )
    approval_policy = (
        "human_approval_required" if requires_approval else "auto_queue_public_low_risk"
    )
    status = "awaiting_approval" if requires_approval else "queued"
    return CompiledAction(
        action_id="action_" + _digest(opportunity.opportunity_id, action_type, objective),
        opportunity_id=opportunity.opportunity_id,
        action_type=action_type,
        dossier_id=opportunity.dossier_id,
        evidence_ids=opportunity.evidence_ids,
        source_ids=opportunity.source_ids,
        objective=objective,
        expected_information_gain=opportunity.expected_information_gain,
        budget=budget,
        success_criteria=success_criteria,
        failure_criteria=failure_criteria,
        approval_policy=approval_policy,
        status=status,
        details=details,
        expires_at=opportunity.expires_at,
        access_class=effective_access_class,
        private_browser=private_browser,
        login_required=login_required,
        private_feed=private_feed,
    )


__all__ = [
    "ACTION_TYPES",
    "ActionAccessClass",
    "ActionBudget",
    "CompiledAction",
    "compile_action",
]
