from __future__ import annotations

import calendar
import copy
from datetime import datetime, timedelta, timezone

from getinfo.sources.models import ProfileClaim

UTC = timezone.utc
CATEGORIES = {"factual", "semantic", "research_hypothesis"}
STATES = {"candidate", "supported", "disputed", "unresolved", "refuted"}


def key(value):
    return f'{value["id"]}@{value["revision"]}'


def instant(value: str):
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("timestamp timezone required")
    return result


def bounds(value):
    if value is None:
        return None
    text, precision = value["value"], value["precision"]
    if precision == "timestamp":
        point = instant(text)
        return point, point
    if precision == "year":
        lower = datetime(int(text), 1, 1, tzinfo=UTC)
        return lower, lower.replace(year=lower.year + 1)
    if precision == "month":
        lower = datetime.strptime(text, "%Y-%m").replace(tzinfo=UTC)
        return lower, lower + timedelta(days=calendar.monthrange(lower.year, lower.month)[1])
    if precision == "day":
        lower = datetime.strptime(text, "%Y-%m-%d").replace(tzinfo=UTC)
        return lower, lower + timedelta(days=1)
    raise ValueError("unknown date precision")


def date(value, precision="timestamp"):
    return {"value": value, "precision": precision} if value else None


def validate_assertion(value):
    if value["epistemicCategory"] not in CATEGORIES or value["verification"]["state"] not in STATES:
        raise ValueError("invalid assertion dimensions")
    if value["object"]["kind"] not in {"reference", "value"}:
        raise ValueError("invalid assertion object")
    if not value["subject"].get("id") or not value["predicate"].strip():
        raise ValueError("assertion subject and predicate required")
    for field in ("validFrom", "validTo", "publishedAt", "observedAt", "recordedAt", "asOf"):
        bounds(value[field])
    start, end = bounds(value["validFrom"]), bounds(value["validTo"])
    if start and end and start[0] > end[1]:
        raise ValueError("reversed validity interval")
    action = value["revisionAction"]
    if action not in {"assertion", "correction", "retraction", "supersession"}:
        raise ValueError("invalid revision action")
    if action != "assertion" and (not value["supersedes"] or not (value["revisionReason"] or "").strip()):
        raise ValueError("revision needs prior reference and reason")
    if action == "assertion" and value["supersedes"] is not None:
        raise ValueError("supersession needs explicit action")


def latest(values, as_of):
    result = {}
    cutoff = instant(as_of)
    for value in values:
        recorded = bounds(value["recordedAt"])
        if recorded and recorded[0] > cutoff:
            continue
        if value["id"] not in result or value["revision"] > result[value["id"]]["revision"]:
            result[value["id"]] = value
    return list(result.values())


def temporal_status(value, as_of, *, freshness_days=30):
    cutoff = instant(as_of)
    if value["revisionAction"] == "retraction":
        return "historical"
    start, end = bounds(value["validFrom"]), bounds(value["validTo"])
    if end:
        imprecise = value["validTo"]["precision"] in {"year", "month"}
        boundary = end[0] if value["intervalConvention"] == "half_open" and not imprecise else end[1]
        if cutoff >= boundary:
            return "historical"
        # A year/month boundary cannot be interpreted as an exact transition.
        if cutoff >= end[0] and imprecise:
            return "unknown"
    if start and cutoff < (start[0] if value["validFrom"]["precision"] in {"timestamp", "day"} else start[1]):
        return "unknown"
    if value["intervalConvention"] == "not_applicable":
        return "atemporal"
    observed = bounds(value["observedAt"])
    if value["qualifiers"].get("currentBasis") and observed and observed[1] <= cutoff and cutoff - observed[0] <= timedelta(days=freshness_days):
        return "current"
    return "unknown"


def assertion_view(value, as_of, *, freshness_days=30):
    out = copy.deepcopy(value)
    status = temporal_status(value, as_of, freshness_days=freshness_days)
    observed = bounds(value["observedAt"])
    out["asOf"] = date(as_of)
    out["freshness"] = ("historical" if status == "historical" else
                        "recent_observation" if observed and observed[0] <= instant(as_of)
                        and instant(as_of) - observed[0] <= timedelta(days=freshness_days) else "unknown")
    return out


def adapt_profile_claim(claim: ProfileClaim, as_of: str):
    def legacy_date(text):
        if text is None:
            return None
        precision = "year" if len(text) == 4 else "month" if len(text) == 7 else "day" if len(text) == 10 else "timestamp"
        result = date(text, precision)
        bounds(result)
        return result
    out = {
        "id": claim.id, "revision": 1, "subject": {"id": claim.entity_id, "kind": "person"},
        "predicate": claim.claim_type, "object": {"kind": "value", "value": claim.claim_value},
        "qualifiers": {"legacyAdapter": "ProfileClaim; string value is not a resolved organization"},
        "epistemicCategory": "factual", "validFrom": legacy_date(claim.valid_from), "validTo": legacy_date(claim.valid_to),
        "intervalConvention": "source_unspecified", "publishedAt": None, "observedAt": None, "recordedAt": None,
        "evidenceIds": list(claim.evidence_ids), "verification": {
            "state": "supported" if claim.verification_status == "verified" else "candidate",
            "basis": "not_reviewed", "rationale": "Legacy flag retained; current-source eligibility not inferred",
            "assessedOn": None, "independentCorroboration": "not_assessed"},
        "supersedes": None, "revisionAction": "assertion", "revisionReason": None,
        "asOf": date(as_of), "freshness": "unknown", "origin": "repository_derived",
        "provenance": {"/object": [{"record": "entity_profile_claims_v2:" + claim.id, "path": "/claim_value"}]},
    }
    return assertion_view(out, as_of)
