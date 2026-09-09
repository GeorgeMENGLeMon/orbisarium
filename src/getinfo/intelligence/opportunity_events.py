from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from getinfo.utils import append_jsonl, load_data, utc_now, write_json


AIExecutor = Callable[..., dict[str, Any]]
REMINDER_OFFSETS = (30, 14, 7, 3, 1)
DELIVERY_TARGETS = (
    "dashboard",
    "daily_flash",
    "studyos_draft",
    "external_calendar_candidate",
)
MONTH_NAMES = (
    "january",
    "february",
    "march",
    "april",
    "may",
    "june",
    "july",
    "august",
    "september",
    "october",
    "november",
    "december",
)
ACTION_TYPES = {
    "apply",
    "application",
    "claim",
    "activate",
    "register",
    "registration",
    "submit",
    "submission",
    "enroll",
    "competition_or_challenge",
}
GENERIC_ENTRANCE_TYPES = {
    "careers_index",
    "jobs_index",
    "opportunity_index",
    "program_index",
}
TIMELINE_TYPES = {"timeline", "program_timeline", "schedule"}
ACTION_TEXT_RE = re.compile(
    r"\b(?:"
    r"apply (?:now|for|to|by)|how to apply|applications? (?:are )?open|"
    r"applications? (?:close|end)|register (?:now|for)|submit (?:a |an |your )?"
    r"(?:proposal|application|project|entry)|claim|activate|enroll|sign up|"
    r"call for (?:papers|proposals|competitions|applications)|invites? proposals"
    r")\b"
    r"|申请|报名|提交|领取|激活|注册",
    re.IGNORECASE,
)
ACTION_URL_RE = re.compile(
    r"/(apply|application|applications|register|registration|submit|claim|activate|enroll)(?:[/?#-]|$)",
    re.IGNORECASE,
)
APPOINTMENT_RE = re.compile(
    r"\b(joins?|joined|appointed|appointment|named|hired|promoted)\b|任命|加入.*担任|出任",
    re.IGNORECASE,
)
GENERIC_TITLE_RE = re.compile(
    r"^(?:[\w .&+-]+\s+)?(?:careers?|jobs?|opportunities|program timeline|timeline|"
    r"competitions and hackathons|contests?|opportunity database)$",
    re.IGNORECASE,
)
GENERIC_LISTING_TITLE_RE = re.compile(
    r"\b(?:scholarship|opportunity|competition|contest|hackathon) database\b"
    r"|\b(?:competitions and hackathons|all (?:jobs|opportunities|programs))\b",
    re.IGNORECASE,
)
GENERIC_URL_RE = re.compile(
    r"/(?:careers?|jobs?|opportunities|timeline|schedule|database|contests?)/?$"
    r"|/(?:competitions-and-hackathons|ml-contests)/?$",
    re.IGNORECASE,
)
DIRECT_TARGET_URL_RE = re.compile(
    r"/(?:jobs?|positions?|roles?)/(?:[^/?#]+/)*[^/?#]+"
    r"|/(?:call-for-|callfor|calls?/)[^/?#]+"
    r"|/(?:challenges?|competitions?|fellowships?|scholarships?)/[^/?#]+"
    r"|boards\.(?:greenhouse|lever)\.io/[^/?#]+/(?:jobs?/)?[^/?#]+",
    re.IGNORECASE,
)
SPECIFIC_TARGET_TITLE_RE = re.compile(
    r"\b(?:"
    r"call for (?:papers|proposals|competitions|applications)|"
    r"(?:20\d{2}\s+)?(?:student |research |developer )?"
    r"(?:challenge|competition|hackathon|fellowship|scholarship)|"
    r"summer of code|student developer pack|research credits?|"
    r"imagine cup|activate credits?|github sponsors|"
    r"(?:ai |student |developer |research )?startup program|for startups|"
    r"research (?:engineer|scientist|manager)|machine learning (?:engineer|scientist)|"
    r"software engineer"
    r")\b",
    re.IGNORECASE,
)


def _digest(*parts: object, size: int = 24) -> str:
    raw = "\n".join("" if part is None else str(part) for part in parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:size]


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _now(value: datetime | str | None) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str) and value.strip():
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    else:
        parsed = datetime.now(UTC)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _iso(value: datetime | None) -> str | None:
    return value.astimezone(UTC).isoformat() if value is not None else None


def _string_list(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if not isinstance(value, list):
        return []
    return list(dict.fromkeys(str(item).strip() for item in value if str(item).strip()))


def _mapping(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, dict) else {}


def _title_matched_get_now_cta(title: str, corpus: str) -> bool:
    normalized_title = re.sub(r"\s+", " ", title).strip()
    if len(normalized_title) < 4:
        return False
    normalized_corpus = re.sub(r"\s+", " ", corpus)
    return bool(
        re.search(
            rf"\bget\s+(?:your\s+|the\s+)?{re.escape(normalized_title)}\s+now\b",
            normalized_corpus,
            re.IGNORECASE,
        )
    )


def _parse_datetime(value: Any, timezone_name: str | None) -> tuple[datetime | None, str | None]:
    raw = str(value or "").strip()
    if not raw:
        return None, "date_missing"
    parsed: datetime | None = None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        for pattern in (
            "%B %d, %Y %H:%M",
            "%B %d, %Y",
            "%b %d, %Y %H:%M",
            "%b %d, %Y",
            "%Y年%m月%d日 %H:%M",
            "%Y年%m月%d日",
        ):
            try:
                parsed = datetime.strptime(raw, pattern)
                break
            except ValueError:
                continue
    if parsed is None:
        return None, "date_unparseable"
    if parsed.tzinfo is None:
        if not timezone_name:
            return None, "timezone_missing"
        try:
            parsed = parsed.replace(tzinfo=ZoneInfo(timezone_name))
        except ZoneInfoNotFoundError:
            return None, "timezone_invalid"
    return parsed.astimezone(UTC), None


def _deadline_supported(
    deadline: datetime | None,
    chunks: list[dict[str, Any]],
    raw_deadline: Any,
) -> bool:
    if deadline is None or not chunks:
        return False
    evidence_date = deadline
    raw = str(raw_deadline or "").strip()
    if raw:
        try:
            evidence_date = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            pass
    corpus = "\n".join(str(chunk.get("text") or "") for chunk in chunks).lower()
    local_year = str(evidence_date.year)
    local_day = str(evidence_date.day)
    month_name = MONTH_NAMES[evidence_date.month - 1]
    numeric_markers = (
        f"{evidence_date.month:02d}-{evidence_date.day:02d}",
        f"{evidence_date.month}/{evidence_date.day}",
        f"{evidence_date.month}月{evidence_date.day}",
    )
    return bool(
        local_year in corpus
        and re.search(rf"(?<!\d)0?{re.escape(local_day)}(?!\d)", corpus)
        and (month_name in corpus or any(marker in corpus for marker in numeric_markers))
    )


def _load_profile(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {
            "profile_id": "default_private_profile",
            "facts": {},
            "interests": [],
            "unknowns": ["student_status", "location_country", "time_budget"],
        }
    profile = load_data(path)
    profile.setdefault("profile_id", "default_private_profile")
    profile.setdefault("facts", {})
    profile.setdefault("interests", [])
    profile.setdefault("unknowns", [])
    return profile


def _candidate_rows(
    conn: sqlite3.Connection,
    *,
    limit: int,
    due_only: bool,
    now_iso: str,
) -> list[sqlite3.Row]:
    original_factory = conn.row_factory
    conn.row_factory = sqlite3.Row
    try:
        due_clause = ""
        params: tuple[Any, ...] = (max(1, int(limit)),)
        if due_only:
            due_clause = """
              AND (
                NOT EXISTS (
                  SELECT 1
                  FROM opportunity_events unseen_event
                  WHERE unseen_event.normalized_event_id = ne.id
                )
                OR EXISTS (
                  SELECT 1
                  FROM opportunity_events due_event
                  JOIN opportunity_trackers due_tracker
                    ON due_tracker.event_id = due_event.id
                  WHERE due_event.normalized_event_id = ne.id
                    AND due_tracker.status = 'active'
                    AND due_tracker.next_check_at <= ?
                )
              )
            """
            params = (now_iso, max(1, int(limit)))
        return conn.execute(
            f"""
            SELECT
              ne.id AS normalized_event_id,
              ne.canonical_url,
              ne.fingerprint AS normalized_fingerprint,
              ne.normalized_json,
              re.id AS raw_event_id,
              re.url AS raw_url,
              re.source_id,
              re.provenance_json,
              s.name AS source_name,
              s.type AS source_type
            FROM normalized_events ne
            LEFT JOIN raw_events re ON re.id = ne.raw_event_id
            LEFT JOIN sources s ON s.id = re.source_id
            WHERE (
              ne.normalized_json LIKE '%"is_opportunity"%'
              OR ne.normalized_json LIKE '%"opportunity_watch"%'
            )
            {due_clause}
            ORDER BY ne.id
            LIMIT ?
            """,
            params,
        ).fetchall()
    finally:
        conn.row_factory = original_factory


def _document_context(
    conn: sqlite3.Connection,
    normalized_event_id: str,
) -> tuple[list[dict[str, Any]], list[str]]:
    rows = conn.execute(
        """
        SELECT dc.id, dc.text, dc.content_hash, sd.id AS document_id, sd.source_url
        FROM source_documents sd
        JOIN document_chunks dc ON dc.document_id = sd.id
        WHERE sd.normalized_event_id = ?
        ORDER BY sd.id, dc.chunk_index
        """,
        (normalized_event_id,),
    ).fetchall()
    chunks = [
        {
            "id": str(row[0]),
            "text": str(row[1] or ""),
            "content_hash": str(row[2] or ""),
            "document_id": str(row[3]),
            "source_url": str(row[4] or ""),
        }
        for row in rows
    ]
    urls = list(dict.fromkeys(chunk["source_url"] for chunk in chunks if chunk["source_url"]))
    return chunks, urls


def _eligibility_rules(opportunity: dict[str, Any]) -> dict[str, Any]:
    explicit = _mapping(opportunity.get("eligibility_rules"))
    labels = _string_list(opportunity.get("eligibility"))
    if "students" in labels and "student_required" not in explicit:
        explicit["student_required"] = True
    explicit["labels"] = labels
    return explicit


def _fallback_event(row: sqlite3.Row, chunks: list[dict[str, Any]]) -> dict[str, Any]:
    try:
        normalized = json.loads(str(row["normalized_json"]))
    except (TypeError, json.JSONDecodeError):
        normalized = {}
    opportunity = _mapping(normalized.get("opportunity"))
    canonical_url = str(row["canonical_url"] or row["raw_url"] or normalized.get("url") or "")
    action_url = str(opportunity.get("action_url") or "")
    title = str(normalized.get("title") or normalized.get("name") or row["source_name"] or "Opportunity")
    return {
        "title": title,
        "organizer": str(opportunity.get("organizer") or row["source_name"] or ""),
        "event_type": str(
            opportunity.get("event_type")
            or opportunity.get("action_type")
            or "opportunity"
        ),
        "canonical_url": canonical_url,
        "official_url": str(opportunity.get("official_url") or canonical_url),
        "action_url": action_url,
        "action_type": str(opportunity.get("action_type") or ""),
        "action_required": bool(opportunity.get("action_required")),
        "rolling": bool(opportunity.get("rolling")),
        "ongoing": bool(opportunity.get("ongoing")),
        "application_open_at": opportunity.get("application_open_at"),
        "deadline_at": opportunity.get("deadline_at"),
        "deadline_timezone": str(opportunity.get("deadline_timezone") or ""),
        "deadline_text": str(opportunity.get("deadline_text") or ""),
        "event_start_at": opportunity.get("event_start_at"),
        "event_end_at": opportunity.get("event_end_at"),
        "eligibility_rules": _eligibility_rules(opportunity),
        "benefits": _string_list(opportunity.get("benefits")),
        "deliverables": _string_list(opportunity.get("deliverables")),
        "evidence_ids": [chunk["id"] for chunk in chunks],
        "uncertainty": _string_list(opportunity.get("uncertainty")),
        "source_payload": opportunity,
    }


def _default_ai_executor(**kwargs: Any) -> dict[str, Any]:
    from getinfo.intelligence.ai_agents import run_quality_checked_ai_agent

    return run_quality_checked_ai_agent(**kwargs)


def _ai_events(
    *,
    row: sqlite3.Row,
    chunks: list[dict[str, Any]],
    fallback_event: dict[str, Any],
    profile: dict[str, Any],
    artifact_dir: Path,
    run_id: str,
    ai_mode: str,
    ai_executor: AIExecutor | None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    if ai_mode in {"deterministic", "none", "off", "disabled"}:
        return [fallback_event], {"status": "deterministic"}
    executor = ai_executor or _default_ai_executor
    known_evidence = [chunk["id"] for chunk in chunks]
    fallback = {"events": [fallback_event], "unresolved_fields": []}
    payload = executor(
        agent_id="opportunity_event_extractor_agent",
        task=(
            "Read this opportunity entrance as a researcher and program applicant. Split list/index pages "
            "into concrete opportunity events. Extract only dates, eligibility, benefits, required deliverables, "
            "and URLs supported by the supplied chunks. Mark rolling=true or ongoing=true only when the source "
            "explicitly says the opportunity remains open, is reviewed on a rolling basis, or is currently available. "
            "Return an empty events array when the evidence contains no concrete applicant action. Assess personal fit against explicit profile facts only; "
            "unknown facts remain unknown. Propose a preparation route whose source-required steps are separated "
            "from system-planned steps. Never invent a deadline, timezone, eligibility fact, or quoted requirement."
        ),
        evidence_pack={
            "normalized_event_id": str(row["normalized_event_id"]),
            "canonical_url": str(row["canonical_url"] or ""),
            "source_name": str(row["source_name"] or ""),
            "source_type": str(row["source_type"] or ""),
            "chunks": chunks,
            "known_evidence_ids": known_evidence,
            "personal_opportunity_profile": profile,
        },
        output_contract={
            "type": "object",
            "required": ["events", "unresolved_fields"],
            "properties": {
                "events": {"type": "array"},
                "unresolved_fields": {"type": "array"},
            },
        },
        artifact_dir=artifact_dir / "opportunity-ai",
        run_id=run_id,
        mode=ai_mode,
        fallback=fallback,
        timeout=180,
        max_attempts=3,
        min_total_text_chars=350,
        # This lane extracts evidence-bound facts. The downstream validator
        # enforces chunk ids, source URLs, and unknown-field handling; the
        # research-depth critic belongs to dossier synthesis, not extraction.
        semantic_review=False,
        allow_dispatch=False,
    )
    raw_events = payload.get("events") if isinstance(payload, dict) else None
    events = [dict(item) for item in raw_events or [] if isinstance(item, dict)]
    trace = _mapping(payload.get("_ai"))
    trace["explicit_empty_events"] = isinstance(raw_events, list) and not raw_events
    return events, trace


def _validated_event(
    candidate: dict[str, Any],
    *,
    fallback: dict[str, Any],
    chunks: list[dict[str, Any]],
    source_urls: list[str],
) -> dict[str, Any] | None:
    title = str(candidate.get("title") or "").strip()
    if not title:
        return None
    known_evidence = {chunk["id"] for chunk in chunks}
    requested_evidence = _string_list(candidate.get("evidence_ids"))
    if any(item not in known_evidence for item in requested_evidence):
        return None
    cited = [item for item in requested_evidence if item in known_evidence]
    if chunks and not cited:
        return None
    canonical_url = str(
        candidate.get("canonical_url")
        or candidate.get("official_url")
        or candidate.get("action_url")
        or fallback.get("canonical_url")
        or ""
    )
    if not canonical_url:
        return None
    event = {
        **fallback,
        **candidate,
        "title": title,
        "organizer": str(candidate.get("organizer") or fallback.get("organizer") or ""),
        "event_type": str(candidate.get("event_type") or fallback.get("event_type") or "opportunity"),
        "canonical_url": canonical_url,
        "official_url": str(candidate.get("official_url") or canonical_url),
        "action_url": str(candidate.get("action_url") or fallback.get("action_url") or ""),
        "action_type": str(candidate.get("action_type") or fallback.get("action_type") or ""),
        "action_required": bool(
            candidate.get("action_required")
            if "action_required" in candidate
            else fallback.get("action_required")
        ),
        "rolling": bool(candidate.get("rolling") if "rolling" in candidate else fallback.get("rolling")),
        "ongoing": bool(candidate.get("ongoing") if "ongoing" in candidate else fallback.get("ongoing")),
        "eligibility_rules": {
            **_mapping(fallback.get("eligibility_rules")),
            **_mapping(candidate.get("eligibility_rules")),
        },
        "benefits": _string_list(candidate.get("benefits") or fallback.get("benefits")),
        "deliverables": _string_list(candidate.get("deliverables") or fallback.get("deliverables")),
        "evidence_ids": cited,
        "source_urls": list(
            dict.fromkeys(
                [
                    *source_urls,
                    canonical_url,
                    str(candidate.get("official_url") or ""),
                    str(candidate.get("action_url") or ""),
                ]
            )
        ),
    }
    corpus = "\n".join(str(chunk.get("text") or "") for chunk in chunks)
    if _title_matched_get_now_cta(title, corpus):
        event["action_url"] = str(event.get("action_url") or canonical_url)
        event["action_required"] = True
        event["ongoing"] = True
    event["source_urls"] = [url for url in event["source_urls"] if url]
    return event


def _opportunity_quality_gate(
    event: dict[str, Any],
    chunks: list[dict[str, Any]],
) -> dict[str, Any]:
    """Separate actionable opportunities from news and generic entrance pages."""

    source_payload = _mapping(event.get("source_payload"))
    corpus = "\n".join(str(chunk.get("text") or "") for chunk in chunks)
    title = str(event.get("title") or "").strip()
    event_type = str(event.get("event_type") or "").strip().lower()
    action_type = str(event.get("action_type") or source_payload.get("action_type") or "").strip().lower()
    action_url = str(event.get("action_url") or "").strip()
    canonical_url = str(event.get("canonical_url") or "").strip()
    target_url = action_url or canonical_url
    title_matched_get_now = _title_matched_get_now_cta(title, corpus)
    action_in_text = bool(ACTION_TEXT_RE.search(corpus) or title_matched_get_now)
    action_in_url = bool(action_url and ACTION_URL_RE.search(action_url))
    structured_action = bool(
        event.get("action_required")
        or source_payload.get("action_required")
        or action_type in ACTION_TYPES
    )
    # Upstream keyword extraction may mark ordinary news as action-required.
    # Promotion therefore needs an actual action-shaped URL or action language
    # in the cited source, rather than trusting that derived boolean alone.
    action_supported = bool(action_url and (action_in_url or action_in_text))

    rolling_supported = bool(
        event.get("rolling")
        and re.search(r"\brolling(?: basis)?\b|滚动", corpus, re.IGNORECASE)
    )
    ongoing_supported = bool(
        event.get("ongoing")
        and (
            title_matched_get_now
            or re.search(
                r"\b(ongoing|currently available|available now|while .* remains open)\b|长期有效|当前可用|持续开放",
                corpus,
                re.IGNORECASE,
            )
        )
    )
    deadline_text = str(event.get("deadline_text") or "").strip()
    deadline_text_supported = bool(
        deadline_text
        and re.search(
            r"\b(deadline|apply by|applications? (?:close|end)|closes|due|submit by)\b"
            r"|截止|报名.{0,12}(?:截至|截止)|提交.{0,12}(?:截至|截止)",
            deadline_text,
            re.IGNORECASE,
        )
    )
    has_dated_window = bool(
        event.get("deadline_at")
        or deadline_text_supported
        or event.get("application_open_at")
        or event.get("event_start_at")
        or event.get("event_end_at")
    )
    availability_kind = (
        "rolling"
        if rolling_supported
        else "ongoing"
        if ongoing_supported
        else "dated_window"
        if has_dated_window
        else "unknown"
    )
    direct_target_url = bool(target_url and DIRECT_TARGET_URL_RE.search(target_url))
    specific_target_title = bool(SPECIFIC_TARGET_TITLE_RE.search(title))
    concrete_target = bool(
        has_dated_window
        or rolling_supported
        or ongoing_supported
        or _string_list(event.get("deliverables"))
        or direct_target_url
        or specific_target_title
    )
    generic_listing = bool(
        GENERIC_TITLE_RE.fullmatch(title)
        or GENERIC_LISTING_TITLE_RE.search(title)
        or (target_url and GENERIC_URL_RE.search(target_url))
    )
    generic_entrance_hint = bool(
        event_type in GENERIC_ENTRANCE_TYPES
        or action_type in GENERIC_ENTRANCE_TYPES
        or generic_listing
    )
    generic_entrance = bool(generic_listing or (generic_entrance_hint and not concrete_target))
    timeline = bool(
        event_type in TIMELINE_TYPES
        or action_type in TIMELINE_TYPES
        or re.search(r"\b(?:timeline|schedule)\b", title, re.IGNORECASE)
    )

    reason_codes: list[str] = []
    if source_payload.get("is_opportunity") is False:
        decision = "rejected"
        reason_codes.append("source_marked_not_opportunity")
    elif timeline and not action_supported:
        decision = "rejected"
        reason_codes.append("timeline_without_action")
    elif generic_entrance and not (timeline and action_supported):
        decision = "rejected"
        reason_codes.append("entrance_without_concrete_target")
    elif APPOINTMENT_RE.search(title) and not action_in_url:
        decision = "rejected"
        reason_codes.append("non_applicant_actor")
    elif not concrete_target:
        decision = "rejected"
        reason_codes.append("non_actionable_source_record")
    elif not action_supported:
        decision = "verifying"
        reason_codes.append("missing_supported_action_url")
    elif availability_kind == "unknown":
        decision = "verifying"
        reason_codes.append("availability_not_verified")
    else:
        decision = "accepted"
        reason_codes.append("actionable_opportunity_supported")

    return {
        "decision": decision,
        "reason_codes": reason_codes,
        "action_supported": action_supported,
        "structured_action_claim": structured_action,
        "action_url": action_url or None,
        "concrete_target": concrete_target,
        "direct_target_url": direct_target_url,
        "specific_target_title": specific_target_title,
        "generic_entrance": generic_entrance,
        "availability_kind": availability_kind,
        "deadline_text_supported": deadline_text_supported,
        "rolling_supported": rolling_supported,
        "ongoing_supported": ongoing_supported,
        "evidence_ids": _string_list(event.get("evidence_ids")),
    }


def _pre_ai_rejection(
    fallback_event: dict[str, Any],
    chunks: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Reject obvious false positives before spending an AI extraction call.

    Generic indexes and timelines intentionally continue to the extractor: they
    may contain concrete child opportunities that need to be split out. This
    guard only handles records whose own cited text is already sufficient to
    prove that they are not applicant-facing opportunities.
    """

    gate = _opportunity_quality_gate(fallback_event, chunks)
    if gate.get("decision") != "rejected":
        return None
    hard_rejections = {
        "source_marked_not_opportunity",
        "non_applicant_actor",
        "non_actionable_source_record",
    }
    if not hard_rejections.intersection(_string_list(gate.get("reason_codes"))):
        return None
    return gate


def _event_dates(
    event: dict[str, Any],
    chunks: list[dict[str, Any]],
) -> tuple[dict[str, datetime | None], list[str]]:
    timezone_name = str(event.get("deadline_timezone") or "").strip() or None
    uncertainty = _string_list(event.get("uncertainty"))
    dates: dict[str, datetime | None] = {}
    for field in ("application_open_at", "deadline_at", "event_start_at", "event_end_at"):
        parsed, issue = _parse_datetime(event.get(field), timezone_name)
        dates[field] = parsed
        if event.get(field) and issue:
            uncertainty.append(f"{field}:{issue}")
    if dates["deadline_at"] and not _deadline_supported(
        dates["deadline_at"],
        chunks,
        event.get("deadline_at"),
    ):
        dates["deadline_at"] = None
        uncertainty.append("deadline_at:not_supported_by_cited_chunk")
    return dates, list(dict.fromkeys(uncertainty))


def _verification_status(
    event: dict[str, Any],
    dates: dict[str, datetime | None],
    uncertainty: list[str],
    quality_gate: dict[str, Any],
) -> str:
    if quality_gate.get("decision") == "rejected":
        return "rejected"
    if quality_gate.get("rolling_supported") and event.get("evidence_ids"):
        return "verified_rolling"
    if quality_gate.get("ongoing_supported") and event.get("evidence_ids"):
        return "verified_ongoing"
    deadline_supplied = bool(event.get("deadline_at") or event.get("deadline_text"))
    if dates.get("deadline_at") is not None and event.get("evidence_ids"):
        return "verified"
    if deadline_supplied or event.get("evidence_ids"):
        return "partial"
    if uncertainty:
        return "unverified"
    return "unverified"


def _lifecycle_status(
    *,
    event: dict[str, Any],
    dates: dict[str, datetime | None],
    verification_status: str,
    now: datetime,
) -> str:
    if verification_status == "rejected":
        return "archived"
    if verification_status == "verified_rolling":
        return "rolling"
    if verification_status == "verified_ongoing":
        return "open"
    deadline = dates.get("deadline_at")
    if verification_status != "verified" or deadline is None:
        return "verifying"
    if deadline <= now:
        return "closed"
    if deadline - now <= timedelta(days=7):
        return "closing"
    opens = dates.get("application_open_at")
    if opens is not None and opens > now:
        return "upcoming"
    return "open"


def _tracker_cadence(deadline: datetime | None, now: datetime) -> int:
    if deadline is None:
        return 168
    remaining = deadline - now
    if remaining <= timedelta(days=14):
        return 24
    if remaining <= timedelta(days=60):
        return 72
    return 168


def _personal_match(event: dict[str, Any], profile: dict[str, Any]) -> dict[str, Any]:
    facts = _mapping(profile.get("facts"))
    rules = _mapping(event.get("eligibility_rules"))
    labels = _string_list(rules.get("labels"))
    matched: list[str] = []
    gaps: list[str] = []
    failures: list[str] = []
    dimensions: dict[str, Any] = {}
    score = 0.5

    student_required = bool(rules.get("student_required") or "students" in labels)
    if student_required:
        student_status = facts.get("student_status")
        dimensions["student_status"] = student_status
        if student_status is True:
            matched.append("Explicit profile confirms current student status.")
            score += 0.2
        elif student_status is False:
            failures.append("Program requires current student status.")
            score = 0.0
        else:
            gaps.append("Confirm current student status and accepted proof.")

    allowed_regions = _string_list(rules.get("allowed_regions"))
    if allowed_regions and "global" not in {item.lower() for item in allowed_regions}:
        country = str(facts.get("location_country") or "").upper()
        dimensions["region"] = country or "unknown"
        if not country:
            gaps.append("Confirm location or citizenship eligibility.")
        elif country in {item.upper() for item in allowed_regions}:
            matched.append(f"Profile region {country} appears in the allowed-region list.")
            score += 0.1
        else:
            failures.append(f"Profile region {country} is not in the stated allowed-region list.")

    for key in ("citizenship", "minimum_age", "maximum_age", "graduation_window"):
        if key in rules and facts.get(key) is None:
            gaps.append(f"Confirm {key.replace('_', ' ')} before applying.")

    interests = " ".join(_string_list(profile.get("interests"))).lower()
    event_text = " ".join(
        [
            str(event.get("title") or ""),
            str(event.get("event_type") or ""),
            " ".join(_string_list(event.get("benefits"))),
        ]
    ).lower()
    domain_terms = {"ai", "research", "developer", "agent", "systems", "finance", "student"}
    overlap = sorted(term for term in domain_terms if term in interests and term in event_text)
    dimensions["interest_overlap"] = overlap
    if overlap:
        matched.append("Interest overlap: " + ", ".join(overlap) + ".")
        score += min(0.1, len(overlap) * 0.04)
    if event.get("evidence_ids"):
        score += 0.1
        dimensions["evidence_grounded"] = True

    if failures:
        eligibility_status = "ineligible"
    elif gaps:
        eligibility_status = "unknown"
    else:
        eligibility_status = "eligible"
    score = max(0.0, min(1.0, score))
    rationale = (
        "Hard eligibility failed; do not promote to application preparation."
        if failures
        else "Potentially relevant, but hard eligibility needs confirmation."
        if gaps
        else "Explicit profile facts satisfy the currently extracted hard eligibility rules."
    )
    return {
        "profile_id": str(profile.get("profile_id") or "default_private_profile"),
        "eligibility_status": eligibility_status,
        "fit_score": score,
        "fit_dimensions": dimensions,
        "matched_reasons": matched,
        "gaps": [*failures, *gaps],
        "rationale": rationale,
    }


def _due(deadline: datetime | None, days_before: float, now: datetime) -> str | None:
    if deadline is None:
        return None
    proposed = deadline - timedelta(days=days_before)
    return _iso(max(now, proposed))


def _preparation_route(
    event_id: str,
    event: dict[str, Any],
    deadline: datetime | None,
    now: datetime,
) -> list[dict[str, Any]]:
    base = [
        ("eligibility", "Confirm eligibility and required proof", 30, "Eligibility decision record"),
        ("registration", "Create registration and submission accounts", 21, "Registration receipt"),
        ("scope", "Choose track and freeze a bounded proposal", 14, "One-page scope and success criteria"),
        ("build", "Build the smallest reviewable submission", 7, "Working prototype or draft"),
        ("final_qa", "Run compliance, evidence, and submission QA", 2, "Final QA checklist"),
        ("submission", "Submit early and preserve proof", 0.25, "Submission receipt and immutable copy"),
    ]
    steps: list[dict[str, Any]] = [
        {
            "phase": phase,
            "title": title,
            "due_at": _due(deadline, offset, now),
            "deliverable": deliverable,
            "origin": "system_planned",
            "evidence_ids": [],
        }
        for phase, title, offset, deliverable in base
    ]
    for deliverable in _string_list(event.get("deliverables")):
        steps.insert(
            max(4, len(steps) - 2),
            {
                "phase": "submission_material",
                "title": f"Prepare required material: {deliverable}",
                "due_at": _due(deadline, 3, now),
                "deliverable": deliverable,
                "origin": "source_required",
                "evidence_ids": _string_list(event.get("evidence_ids")),
            },
        )
    previous_id: str | None = None
    for sequence, step in enumerate(steps, start=1):
        step_id = "opp_step_" + _digest(event_id, step["phase"], step["title"])
        step["id"] = step_id
        step["sequence_no"] = sequence
        step["dependency_ids"] = [previous_id] if previous_id else []
        previous_id = step_id
    return steps


def _upsert_event(
    conn: sqlite3.Connection,
    *,
    event_id: str,
    row: sqlite3.Row,
    run_id: str,
    event: dict[str, Any],
    dates: dict[str, datetime | None],
    lifecycle_status: str,
    verification_status: str,
    uncertainty: list[str],
    fingerprint: str,
    next_check_at: str | None,
    now_iso: str,
) -> tuple[bool, bool, str | None]:
    existing = conn.execute(
        "SELECT origin_run_id, first_seen_at, content_fingerprint FROM opportunity_events WHERE id = ?",
        (event_id,),
    ).fetchone()
    created = existing is None
    previous_fingerprint = str(existing[2]) if existing else None
    changed = previous_fingerprint is not None and previous_fingerprint != fingerprint
    origin_run_id = str(existing[0]) if existing else run_id
    first_seen_at = str(existing[1]) if existing else now_iso
    conn.execute(
        """
        INSERT INTO opportunity_events
          (id, normalized_event_id, source_id, origin_run_id, last_seen_run_id,
           canonical_url, official_url, action_url, title, organizer, event_type,
           lifecycle_status, verification_status, application_open_at, deadline_at,
           deadline_timezone, event_start_at, event_end_at, eligibility_json,
           benefits_json, deliverables_json, evidence_ids_json, source_urls_json,
           uncertainty_json, content_fingerprint, event_json, first_seen_at,
           last_seen_at, next_check_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          normalized_event_id=excluded.normalized_event_id,
          source_id=excluded.source_id,
          last_seen_run_id=excluded.last_seen_run_id,
          canonical_url=excluded.canonical_url,
          official_url=excluded.official_url,
          action_url=excluded.action_url,
          title=excluded.title,
          organizer=excluded.organizer,
          event_type=excluded.event_type,
          lifecycle_status=excluded.lifecycle_status,
          verification_status=excluded.verification_status,
          application_open_at=excluded.application_open_at,
          deadline_at=excluded.deadline_at,
          deadline_timezone=excluded.deadline_timezone,
          event_start_at=excluded.event_start_at,
          event_end_at=excluded.event_end_at,
          eligibility_json=excluded.eligibility_json,
          benefits_json=excluded.benefits_json,
          deliverables_json=excluded.deliverables_json,
          evidence_ids_json=excluded.evidence_ids_json,
          source_urls_json=excluded.source_urls_json,
          uncertainty_json=excluded.uncertainty_json,
          content_fingerprint=excluded.content_fingerprint,
          event_json=excluded.event_json,
          last_seen_at=excluded.last_seen_at,
          next_check_at=excluded.next_check_at,
          updated_at=excluded.updated_at
        """,
        (
            event_id,
            str(row["normalized_event_id"]),
            str(row["source_id"] or ""),
            origin_run_id,
            run_id,
            str(event["canonical_url"]),
            str(event.get("official_url") or ""),
            str(event.get("action_url") or ""),
            str(event["title"]),
            str(event.get("organizer") or ""),
            str(event.get("event_type") or "opportunity"),
            lifecycle_status,
            verification_status,
            _iso(dates.get("application_open_at")),
            _iso(dates.get("deadline_at")),
            str(event.get("deadline_timezone") or ""),
            _iso(dates.get("event_start_at")),
            _iso(dates.get("event_end_at")),
            _json(_mapping(event.get("eligibility_rules"))),
            _json(_string_list(event.get("benefits"))),
            _json(_string_list(event.get("deliverables"))),
            _json(_string_list(event.get("evidence_ids"))),
            _json(_string_list(event.get("source_urls"))),
            _json(uncertainty),
            fingerprint,
            _json(event),
            first_seen_at,
            now_iso,
            next_check_at,
            now_iso,
        ),
    )
    return created, changed, previous_fingerprint


def _store_match(
    conn: sqlite3.Connection,
    *,
    event_id: str,
    profile: dict[str, Any],
    match: dict[str, Any],
    now_iso: str,
) -> None:
    conn.execute(
        """
        INSERT INTO opportunity_matches
          (event_id, profile_id, eligibility_status, fit_score, fit_dimensions_json,
           matched_reasons_json, gaps_json, rationale, profile_snapshot_json, assessed_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(event_id, profile_id) DO UPDATE SET
          eligibility_status=excluded.eligibility_status,
          fit_score=excluded.fit_score,
          fit_dimensions_json=excluded.fit_dimensions_json,
          matched_reasons_json=excluded.matched_reasons_json,
          gaps_json=excluded.gaps_json,
          rationale=excluded.rationale,
          profile_snapshot_json=excluded.profile_snapshot_json,
          assessed_at=excluded.assessed_at
        """,
        (
            event_id,
            match["profile_id"],
            match["eligibility_status"],
            match["fit_score"],
            _json(match["fit_dimensions"]),
            _json(match["matched_reasons"]),
            _json(match["gaps"]),
            match["rationale"],
            _json(profile),
            now_iso,
        ),
    )


def _store_steps(
    conn: sqlite3.Connection,
    *,
    event_id: str,
    steps: list[dict[str, Any]],
    now_iso: str,
) -> None:
    conn.execute(
        "DELETE FROM opportunity_preparation_steps WHERE event_id = ? AND status = 'planned'",
        (event_id,),
    )
    for step in steps:
        conn.execute(
            """
            INSERT INTO opportunity_preparation_steps
              (id, event_id, sequence_no, phase, title, status, due_at, deliverable,
               dependency_ids_json, evidence_ids_json, step_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, 'planned', ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
              sequence_no=excluded.sequence_no,
              phase=excluded.phase,
              title=excluded.title,
              due_at=excluded.due_at,
              deliverable=excluded.deliverable,
              dependency_ids_json=excluded.dependency_ids_json,
              evidence_ids_json=excluded.evidence_ids_json,
              step_json=excluded.step_json,
              updated_at=excluded.updated_at
            """,
            (
                step["id"],
                event_id,
                step["sequence_no"],
                step["phase"],
                step["title"],
                step["due_at"],
                step["deliverable"],
                _json(step["dependency_ids"]),
                _json(step["evidence_ids"]),
                _json(step),
                now_iso,
                now_iso,
            ),
        )


def _store_reminders(
    conn: sqlite3.Connection,
    *,
    event_id: str,
    title: str,
    deadline: datetime | None,
    verification_status: str,
    now: datetime,
    now_iso: str,
) -> int:
    conn.execute(
        """
        UPDATE opportunity_reminders
        SET status = 'cancelled', updated_at = ?
        WHERE event_id = ? AND status = 'scheduled'
        """,
        (now_iso, event_id),
    )
    if verification_status != "verified" or deadline is None or deadline <= now:
        return 0
    count = 0
    for days in REMINDER_OFFSETS:
        remind_at = deadline - timedelta(days=days)
        if remind_at <= now:
            continue
        kind = f"deadline_{days}d"
        reminder_id = "opp_reminder_" + _digest(event_id, kind)
        payload = {
            "event_id": event_id,
            "title": title,
            "reminder_kind": kind,
            "deadline_at": _iso(deadline),
            "delivery_targets": list(DELIVERY_TARGETS),
            "external_calendar_requires_approval": True,
        }
        conn.execute(
            """
            INSERT INTO opportunity_reminders
              (id, event_id, reminder_kind, remind_at, status, delivery_targets_json,
               reminder_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, 'scheduled', ?, ?, ?, ?)
            ON CONFLICT(event_id, reminder_kind) DO UPDATE SET
              remind_at=excluded.remind_at,
              status='scheduled',
              delivery_targets_json=excluded.delivery_targets_json,
              reminder_json=excluded.reminder_json,
              updated_at=excluded.updated_at
            """,
            (
                reminder_id,
                event_id,
                kind,
                _iso(remind_at),
                _json(list(DELIVERY_TARGETS)),
                _json(payload),
                now_iso,
                now_iso,
            ),
        )
        count += 1
    return count


def _store_tracker(
    conn: sqlite3.Connection,
    *,
    event_id: str,
    source_urls: list[str],
    fingerprint: str,
    change_state: str,
    status: str,
    cadence_hours: int,
    now: datetime,
    now_iso: str,
) -> str:
    next_check = _iso(now + timedelta(hours=cadence_hours)) or now_iso
    payload = {
        "event_id": event_id,
        "source_urls": source_urls,
        "cadence_hours": cadence_hours,
        "status": status,
        "change_state": change_state,
        "content_fingerprint": fingerprint,
    }
    conn.execute(
        """
        INSERT INTO opportunity_trackers
          (event_id, status, cadence_hours, source_urls_json, last_checked_at,
           next_check_at, last_fingerprint, change_state, tracker_json, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(event_id) DO UPDATE SET
          status=excluded.status,
          cadence_hours=excluded.cadence_hours,
          source_urls_json=excluded.source_urls_json,
          last_checked_at=excluded.last_checked_at,
          next_check_at=excluded.next_check_at,
          last_fingerprint=excluded.last_fingerprint,
          change_state=excluded.change_state,
          tracker_json=excluded.tracker_json,
          updated_at=excluded.updated_at
        """,
        (
            event_id,
            status,
            cadence_hours,
            _json(source_urls),
            now_iso,
            next_check,
            fingerprint,
            change_state,
            _json(payload),
            now_iso,
        ),
    )
    return next_check


def _queue_verification_task(
    conn: sqlite3.Connection,
    *,
    event_id: str,
    event: dict[str, Any],
    uncertainty: list[str],
    now_iso: str,
) -> None:
    title = str(event.get("title") or "Opportunity")
    organizer = str(event.get("organizer") or "unknown organizer").strip()
    target_url = str(
        event.get("action_url")
        or event.get("official_url")
        or event.get("canonical_url")
        or "unknown official URL"
    ).strip()
    query = (
        "Verify official deadline, timezone, eligibility, and action URL for "
        f"{title} by {organizer} at {target_url}"
    )
    task_payload = {
        "generated_by": "opportunity_events.expand",
        "opportunity_event_id": event_id,
        "objective": "Resolve application-critical facts from an official or direct program page.",
        "evidence_targets": _string_list(event.get("source_urls")),
        "required_evidence": [
            "official_deadline_and_timezone",
            "eligibility_rules",
            "required_deliverables",
            "action_url",
        ],
        "unresolved_fields": uncertainty,
        "success_criteria": [
            "Every normalized date cites an existing document chunk.",
            "Timezone and eligibility are explicit rather than inferred.",
        ],
        "non_goals": ["Do not invent missing dates or treat a community repost as official."],
    }
    task_id = "opp_verify_" + _digest(event_id, query)
    conn.execute(
        """
        INSERT INTO exploration_tasks
          (id, topic_id, parent_hypothesis_id, task_type, status, priority,
           privacy_scope, query, rationale, task_json, created_at, updated_at)
        VALUES (?, 'topic_developer_opportunities', NULL, 'opportunity_verification',
                'queued', 'p0', 'public', ?, ?, ?, ?, ?)
        ON CONFLICT(topic_id, task_type, query) DO UPDATE SET
          status=CASE
            WHEN exploration_tasks.status = 'completed' THEN exploration_tasks.status
            ELSE 'queued'
          END,
          priority='p0',
          rationale=excluded.rationale,
          task_json=excluded.task_json,
          updated_at=excluded.updated_at
        """,
        (
            task_id,
            query,
            "Application-critical facts remain missing or ambiguous; reminders stay disabled until verified.",
            _json(task_payload),
            now_iso,
            now_iso,
        ),
    )


def _repair_missing_verification_tasks(
    conn: sqlite3.Connection,
    *,
    now_iso: str,
) -> int:
    """Restore the evidence-repair invariant for inherited opportunity state."""

    task_rows = conn.execute(
        """
        SELECT task_json
        FROM exploration_tasks
        WHERE task_type = 'opportunity_verification'
          AND status != 'rejected'
        """
    ).fetchall()
    covered_event_ids: set[str] = set()
    for row in task_rows:
        try:
            payload = json.loads(str(row[0] or "{}"))
        except (TypeError, json.JSONDecodeError):
            continue
        event_id = str(
            payload.get("opportunity_event_id") or payload.get("event_id") or ""
        ).strip()
        if event_id:
            covered_event_ids.add(event_id)

    repaired = 0
    event_rows = conn.execute(
        """
        SELECT id, title, canonical_url, official_url, action_url,
               source_urls_json, uncertainty_json, event_json
        FROM opportunity_events
        WHERE verification_status NOT IN ('rejected', 'verified', 'verified_rolling', 'verified_ongoing')
        ORDER BY id
        """
    ).fetchall()
    for row in event_rows:
        event_id = str(row[0])
        if event_id in covered_event_ids:
            continue
        try:
            event = json.loads(str(row[7] or "{}"))
        except (TypeError, json.JSONDecodeError):
            event = {}
        try:
            source_urls = json.loads(str(row[5] or "[]"))
        except (TypeError, json.JSONDecodeError):
            source_urls = []
        try:
            uncertainty = json.loads(str(row[6] or "[]"))
        except (TypeError, json.JSONDecodeError):
            uncertainty = []
        event.update(
            {
                "title": str(row[1] or event.get("title") or "Opportunity"),
                "canonical_url": str(row[2] or event.get("canonical_url") or ""),
                "official_url": str(row[3] or event.get("official_url") or ""),
                "action_url": str(row[4] or event.get("action_url") or ""),
                "source_urls": _string_list(source_urls or event.get("source_urls")),
            }
        )
        _queue_verification_task(
            conn,
            event_id=event_id,
            event=event,
            uncertainty=_string_list(uncertainty),
            now_iso=now_iso,
        )
        covered_event_ids.add(event_id)
        repaired += 1
    return repaired


def _queue_entry_discovery_task(
    conn: sqlite3.Connection,
    *,
    event_id: str,
    event: dict[str, Any],
    reason_codes: list[str],
    now_iso: str,
) -> None:
    """Turn a useful entrance page into a bounded concrete-event discovery task."""

    title = str(event.get("title") or "Opportunity entrance")
    source_urls = _string_list(event.get("source_urls"))
    query = f"Expand current applicant-facing opportunities from the official entrance: {title}"
    task_payload = {
        "generated_by": "opportunity_events.expand",
        "parent_opportunity_event_id": event_id,
        "objective": (
            "Discover current concrete jobs, competitions, fellowships, scholarships, "
            "credits, or application windows linked from this entrance page."
        ),
        "source_urls": source_urls,
        "reason_codes": reason_codes,
        "output_routes": ["source_discovery", "opportunity_watch"],
        "required_outputs": [
            "specific_event_title_and_organizer",
            "direct_official_or_application_url",
            "applicant_action",
            "deadline_with_timezone_or_explicit_rolling_or_ongoing_status",
            "eligibility_and_required_deliverables",
            "supporting_document_chunk_ids",
        ],
        "success_criteria": [
            "Each result is a concrete applicant-facing event rather than another index page.",
            "Every action-critical fact cites a captured official or direct document chunk.",
            "Unknown deadlines remain unknown and do not create reminders.",
        ],
        "non_goals": [
            "Do not promote a listing homepage, timeline, course, documentation page, or news item.",
            "Do not infer dates, eligibility, or open status from stale search snippets.",
        ],
    }
    task_id = "opp_discover_" + _digest(event_id, query)
    conn.execute(
        """
        INSERT INTO exploration_tasks
          (id, topic_id, parent_hypothesis_id, task_type, status, priority,
           privacy_scope, query, rationale, task_json, created_at, updated_at)
        VALUES (?, 'topic_developer_opportunities', NULL, 'opportunity_entry_discovery',
                'queued', 'p0', 'public', ?, ?, ?, ?, ?)
        ON CONFLICT(topic_id, task_type, query) DO UPDATE SET
          status='queued',
          priority='p0',
          rationale=excluded.rationale,
          task_json=excluded.task_json,
          updated_at=excluded.updated_at
        """,
        (
            task_id,
            query,
            "The source is a useful discovery entrance but is not itself an actionable event.",
            _json(task_payload),
            now_iso,
            now_iso,
        ),
    )


def _clear_action_derivatives(
    conn: sqlite3.Connection,
    *,
    event_id: str,
    now_iso: str,
) -> None:
    """Keep a rejected event as provenance, but remove every action-side effect."""

    for table in (
        "opportunity_matches",
        "opportunity_preparation_steps",
        "opportunity_reminders",
        "opportunity_trackers",
    ):
        conn.execute(f"DELETE FROM {table} WHERE event_id = ?", (event_id,))
    conn.execute(
        """
        UPDATE exploration_tasks
        SET status = 'rejected', updated_at = ?
        WHERE task_type = 'opportunity_verification'
          AND task_json LIKE ?
        """,
        (now_iso, f'%"opportunity_event_id": "{event_id}"%'),
    )


def _fingerprint(
    *,
    row: sqlite3.Row,
    event: dict[str, Any],
    chunks: list[dict[str, Any]],
) -> str:
    payload = {
        "normalized_fingerprint": str(row["normalized_fingerprint"] or ""),
        "title": event.get("title"),
        "organizer": event.get("organizer"),
        "urls": event.get("source_urls"),
        "dates": {
            key: event.get(key)
            for key in ("application_open_at", "deadline_at", "event_start_at", "event_end_at")
        },
        "eligibility": event.get("eligibility_rules"),
        "deliverables": event.get("deliverables"),
        "quality_gate": event.get("quality_gate"),
        "chunks": [
            {
                "id": chunk["id"],
                "content_hash": chunk.get("content_hash"),
                "text_hash": _digest(chunk.get("text"), size=32),
            }
            for chunk in chunks
        ],
    }
    return hashlib.sha256(_json(payload).encode("utf-8")).hexdigest()


def _write_markdown(path: Path, events: list[dict[str, Any]]) -> None:
    lines = ["# Opportunity Watch", ""]
    active_events = [item for item in events if item.get("verification_status") != "rejected"]
    if not active_events:
        lines.extend(["本轮没有可展开的具体机会事件。", ""])
    for item in active_events:
        lines.extend(
            [
                f"## {item['title']}",
                "",
                f"- 状态：`{item['lifecycle_status']}` / `{item['verification_status']}`",
                f"- 截止时间：{item.get('deadline_at') or '待核验'}",
                f"- 个人匹配：`{item['match']['eligibility_status']}`，{item['match']['fit_score']:.0%}",
                f"- 申请入口：{item.get('action_url') or item.get('canonical_url')}",
                f"- 下次检查：{item.get('next_check_at') or '待安排'}",
                "",
                "### 准备路线",
                "",
            ]
        )
        for step in item["preparation_steps"]:
            due = step.get("due_at") or "待截止日期核验后安排"
            lines.append(f"- [ ] {step['title']}（{due}，`{step['origin']}`）")
        lines.append("")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def expand_opportunity_events(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    profile_path: Path,
    ai_mode: str = "dynamic",
    limit: int = 20,
    due_only: bool = False,
    now: datetime | str | None = None,
    ai_executor: AIExecutor | None = None,
) -> dict[str, Any]:
    """Expand coarse opportunity signals into an evidence-bound action lifecycle."""

    timestamp = _now(now)
    now_iso = _iso(timestamp) or utc_now()
    profile = _load_profile(Path(profile_path))
    due_transition_count = conn.execute(
        """
        UPDATE opportunity_reminders
        SET status = 'due', updated_at = ?
        WHERE status = 'scheduled' AND remind_at <= ?
        """,
        (now_iso, now_iso),
    ).rowcount
    rows = _candidate_rows(
        conn,
        limit=limit,
        due_only=due_only,
        now_iso=now_iso,
    )
    if not rows:
        verification_task_count = _repair_missing_verification_tasks(
            conn,
            now_iso=now_iso,
        )
        result = {
            "status": "no_candidates",
            "event_count": 0,
            "created_event_count": 0,
            "changed_event_count": 0,
            "verified_event_count": 0,
            "rejected_event_count": 0,
            "pre_ai_rejected_count": 0,
            "verification_task_count": verification_task_count,
            "entry_discovery_task_count": 0,
            "reminder_count": 0,
            "preparation_step_count": 0,
            "due_reminder_transition_count": due_transition_count,
        }
        conn.commit()
        write_json(Path(artifact_dir) / "opportunity-events.json", result)
        _write_markdown(Path(artifact_dir) / "opportunity-reminders.md", [])
        return result

    emitted: list[dict[str, Any]] = []
    created_count = 0
    changed_count = 0
    verified_count = 0
    rejected_count = 0
    pre_ai_rejected_count = 0
    verification_task_count = 0
    entry_discovery_task_count = 0
    reminder_count = 0
    preparation_step_count = 0
    ai_statuses: list[dict[str, Any]] = []

    for row in rows:
        chunks, document_urls = _document_context(conn, str(row["normalized_event_id"]))
        fallback = _fallback_event(row, chunks)
        pre_ai_gate = _pre_ai_rejection(fallback, chunks)
        if pre_ai_gate is not None:
            candidates = [fallback]
            ai_trace = {
                "status": "skipped_pre_ai_quality_gate",
                "reason_codes": _string_list(pre_ai_gate.get("reason_codes")),
            }
            pre_ai_rejected_count += 1
        else:
            candidates, ai_trace = _ai_events(
                row=row,
                chunks=chunks,
                fallback_event=fallback,
                profile=profile,
                artifact_dir=Path(artifact_dir),
                run_id=run_id,
                ai_mode=ai_mode,
                ai_executor=ai_executor,
            )
        ai_statuses.append(
            {
                "normalized_event_id": str(row["normalized_event_id"]),
                "status": str(ai_trace.get("status") or "completed"),
            }
        )
        validated_events = [
            event
            for raw_event in candidates
            if (
                event := _validated_event(
                    raw_event,
                    fallback=fallback,
                    chunks=chunks,
                    source_urls=document_urls,
                )
            )
            is not None
        ]
        if not validated_events and not ai_trace.get("explicit_empty_events"):
            fallback_validated = _validated_event(
                fallback,
                fallback=fallback,
                chunks=chunks,
                source_urls=document_urls,
            )
            if fallback_validated is not None:
                validated_events = [fallback_validated]
        for event in validated_events:
            cited_evidence = set(_string_list(event.get("evidence_ids")))
            cited_chunks = [chunk for chunk in chunks if chunk["id"] in cited_evidence]
            quality_gate = _opportunity_quality_gate(event, cited_chunks)
            event["quality_gate"] = quality_gate
            event_id = "opp_" + _digest(
                str(event.get("organizer") or "").lower(),
                str(event["title"]).lower(),
                str(event.get("action_url") or event["canonical_url"]),
            )
            dates, uncertainty = _event_dates(event, cited_chunks)
            verification = _verification_status(event, dates, uncertainty, quality_gate)
            lifecycle = _lifecycle_status(
                event=event,
                dates=dates,
                verification_status=verification,
                now=timestamp,
            )
            cadence = _tracker_cadence(dates.get("deadline_at"), timestamp)
            next_check = (
                None
                if verification == "rejected"
                else _iso(timestamp + timedelta(hours=cadence)) or now_iso
            )
            fingerprint = _fingerprint(row=row, event=event, chunks=chunks)
            created, changed, previous_fingerprint = _upsert_event(
                conn,
                event_id=event_id,
                row=row,
                run_id=run_id,
                event=event,
                dates=dates,
                lifecycle_status=lifecycle,
                verification_status=verification,
                uncertainty=uncertainty,
                fingerprint=fingerprint,
                next_check_at=next_check,
                now_iso=now_iso,
            )
            change_state = "created" if created else "changed" if changed else "unchanged"
            if verification == "rejected":
                _clear_action_derivatives(conn, event_id=event_id, now_iso=now_iso)
                reason_codes = _string_list(quality_gate.get("reason_codes"))
                if (created or changed) and set(reason_codes).intersection(
                    {"entrance_without_concrete_target", "timeline_without_action"}
                ):
                    _queue_entry_discovery_task(
                        conn,
                        event_id=event_id,
                        event=event,
                        reason_codes=reason_codes,
                        now_iso=now_iso,
                    )
                    entry_discovery_task_count += 1
                created_count += int(created)
                changed_count += int(changed)
                rejected_count += 1
                emitted.append(
                    {
                        "id": event_id,
                        "normalized_event_id": str(row["normalized_event_id"]),
                        "title": str(event["title"]),
                        "organizer": str(event.get("organizer") or ""),
                        "event_type": str(event.get("event_type") or "opportunity"),
                        "canonical_url": str(event["canonical_url"]),
                        "official_url": str(event.get("official_url") or ""),
                        "action_url": str(event.get("action_url") or ""),
                        "lifecycle_status": lifecycle,
                        "verification_status": verification,
                        "deadline_at": _iso(dates.get("deadline_at")),
                        "deadline_timezone": str(event.get("deadline_timezone") or ""),
                        "evidence_ids": _string_list(event.get("evidence_ids")),
                        "uncertainty": uncertainty,
                        "quality_gate": quality_gate,
                        "match": None,
                        "preparation_steps": [],
                        "reminder_count": 0,
                        "tracker_change_state": "not_tracked",
                        "previous_fingerprint": previous_fingerprint,
                        "next_check_at": None,
                    }
                )
                continue
            _store_tracker(
                conn,
                event_id=event_id,
                source_urls=_string_list(event.get("source_urls")),
                fingerprint=fingerprint,
                change_state=change_state,
                status="closed" if lifecycle == "closed" else "active",
                cadence_hours=cadence,
                now=timestamp,
                now_iso=now_iso,
            )
            match = _personal_match(event, profile)
            _store_match(
                conn,
                event_id=event_id,
                profile=profile,
                match=match,
                now_iso=now_iso,
            )
            steps = _preparation_route(event_id, event, dates.get("deadline_at"), timestamp)
            _store_steps(conn, event_id=event_id, steps=steps, now_iso=now_iso)
            reminders_for_event = _store_reminders(
                conn,
                event_id=event_id,
                title=str(event["title"]),
                deadline=dates.get("deadline_at"),
                verification_status=verification,
                now=timestamp,
                now_iso=now_iso,
            )
            if not verification.startswith("verified"):
                _queue_verification_task(
                    conn,
                    event_id=event_id,
                    event=event,
                    uncertainty=uncertainty,
                    now_iso=now_iso,
                )
                verification_task_count += 1
            created_count += int(created)
            changed_count += int(changed)
            verified_count += int(verification.startswith("verified"))
            reminder_count += reminders_for_event
            preparation_step_count += len(steps)
            emitted.append(
                {
                    "id": event_id,
                    "normalized_event_id": str(row["normalized_event_id"]),
                    "title": str(event["title"]),
                    "organizer": str(event.get("organizer") or ""),
                    "event_type": str(event.get("event_type") or "opportunity"),
                    "canonical_url": str(event["canonical_url"]),
                    "official_url": str(event.get("official_url") or ""),
                    "action_url": str(event.get("action_url") or ""),
                    "lifecycle_status": lifecycle,
                    "verification_status": verification,
                    "deadline_at": _iso(dates.get("deadline_at")),
                    "deadline_timezone": str(event.get("deadline_timezone") or ""),
                    "evidence_ids": _string_list(event.get("evidence_ids")),
                    "uncertainty": uncertainty,
                    "quality_gate": quality_gate,
                    "match": match,
                    "preparation_steps": steps,
                    "reminder_count": reminders_for_event,
                    "tracker_change_state": change_state,
                    "previous_fingerprint": previous_fingerprint,
                    "next_check_at": next_check,
                }
            )

    verification_task_count += _repair_missing_verification_tasks(
        conn,
        now_iso=now_iso,
    )
    conn.commit()
    unresolved_count = sum(
        1
        for event in emitted
        if event["verification_status"] != "rejected"
        and not str(event["verification_status"]).startswith("verified")
    )
    status = "pass" if emitted and unresolved_count == 0 else "partial" if emitted else "no_candidates"
    result = {
        "status": status,
        "run_id": run_id,
        "event_count": len(emitted),
        "created_event_count": created_count,
        "changed_event_count": changed_count,
        "verified_event_count": verified_count,
        "rejected_event_count": rejected_count,
        "pre_ai_rejected_count": pre_ai_rejected_count,
        "verification_task_count": verification_task_count,
        "entry_discovery_task_count": entry_discovery_task_count,
        "reminder_count": reminder_count,
        "preparation_step_count": preparation_step_count,
        "due_reminder_transition_count": due_transition_count,
        "matched_event_count": sum(
            1
            for event in emitted
            if event.get("match")
            and event["match"]["eligibility_status"] in {"eligible", "unknown"}
        ),
        "events": emitted,
        "ai_statuses": ai_statuses,
        "generated_at": now_iso,
    }
    artifact_root = Path(artifact_dir)
    write_json(artifact_root / "opportunity-events.json", result)
    _write_markdown(artifact_root / "opportunity-reminders.md", emitted)
    append_jsonl(
        artifact_root / "opportunity-events.jsonl",
        {"event": "opportunity_events.expanded", **{key: value for key, value in result.items() if key != "events"}},
    )
    return result


def audit_opportunity_events(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    now: datetime | str | None = None,
    min_verified_events: int = 0,
) -> dict[str, Any]:
    """Verify that concrete opportunities form a complete, evidence-bound lifecycle."""

    timestamp = _now(now)
    original_factory = conn.row_factory
    conn.row_factory = sqlite3.Row
    try:
        events = conn.execute(
            """
            SELECT oe.*, ot.status AS tracker_status,
              (SELECT COUNT(*) FROM opportunity_matches om
               WHERE om.event_id = oe.id) AS match_count,
              (SELECT COUNT(*) FROM opportunity_preparation_steps ps
               WHERE ps.event_id = oe.id) AS preparation_count,
              (SELECT COUNT(*) FROM opportunity_reminders reminder
               WHERE reminder.event_id = oe.id
                 AND reminder.status IN ('scheduled', 'due')) AS reminder_count
            FROM opportunity_events oe
            LEFT JOIN opportunity_trackers ot ON ot.event_id = oe.id
            ORDER BY oe.id
            """
        ).fetchall()
        task_rows = conn.execute(
            """
            SELECT task_json
            FROM exploration_tasks
            WHERE task_type = 'opportunity_verification'
              AND status NOT IN ('rejected')
            """
        ).fetchall()
    finally:
        conn.row_factory = original_factory

    verification_events: set[str] = set()
    for row in task_rows:
        try:
            payload = json.loads(str(row[0]))
        except (TypeError, json.JSONDecodeError):
            continue
        event_id = str(payload.get("opportunity_event_id") or "")
        if event_id:
            verification_events.add(event_id)

    diagnostics: list[dict[str, str]] = []

    def diagnose(event_id: str, code: str, detail: str) -> None:
        diagnostics.append({"event_id": event_id, "code": code, "detail": detail})

    for event in events:
        event_id = str(event["id"])
        lifecycle = str(event["lifecycle_status"])
        verification = str(event["verification_status"])
        tracker_status = str(event["tracker_status"] or "")
        try:
            event_payload = json.loads(str(event["event_json"] or "{}"))
        except (TypeError, json.JSONDecodeError):
            event_payload = {}
        quality_gate = _mapping(event_payload.get("quality_gate"))

        if verification == "rejected":
            if lifecycle != "archived":
                diagnose(event_id, "invalid_rejected_lifecycle", "Rejected event must be archived.")
            if quality_gate.get("decision") != "rejected" or not _string_list(
                quality_gate.get("reason_codes")
            ):
                diagnose(
                    event_id,
                    "missing_rejection_evidence",
                    "Rejected event lacks a quality-gate reason and evidence record.",
                )
            if int(event["match_count"] or 0) > 0:
                diagnose(event_id, "rejected_event_has_match", "Rejected event retained a personal match.")
            if int(event["preparation_count"] or 0) > 0:
                diagnose(
                    event_id,
                    "rejected_event_has_preparation",
                    "Rejected event retained preparation steps.",
                )
            if int(event["reminder_count"] or 0) > 0:
                diagnose(event_id, "rejected_event_has_reminder", "Rejected event retained reminders.")
            if tracker_status:
                diagnose(event_id, "rejected_event_has_tracker", "Rejected event retained an active tracker.")
            continue

        if int(event["match_count"] or 0) < 1:
            diagnose(event_id, "missing_personal_match", "No personal eligibility and fit assessment exists.")
        if int(event["preparation_count"] or 0) < 6:
            diagnose(event_id, "missing_preparation_route", "Fewer than six sequenced preparation steps exist.")
        if not str(event["action_url"] or event["official_url"] or "").strip():
            diagnose(event_id, "missing_action_url", "No official application or action URL exists.")

        try:
            evidence_ids = json.loads(str(event["evidence_ids_json"] or "[]"))
        except json.JSONDecodeError:
            evidence_ids = []
        evidence_ids = [str(item) for item in evidence_ids if str(item)] if isinstance(evidence_ids, list) else []
        existing_evidence_count = 0
        if evidence_ids:
            placeholders = ",".join("?" for _ in evidence_ids)
            existing_evidence_count = int(
                conn.execute(
                    f"SELECT COUNT(*) FROM document_chunks WHERE id IN ({placeholders})",
                    tuple(evidence_ids),
                ).fetchone()[0]
            )
        if evidence_ids and existing_evidence_count != len(set(evidence_ids)):
            diagnose(event_id, "unknown_evidence_id", "One or more cited document chunks do not exist.")

        if verification == "verified":
            deadline, deadline_issue = _parse_datetime(
                event["deadline_at"],
                str(event["deadline_timezone"] or "") or None,
            )
            if deadline_issue or deadline is None:
                diagnose(event_id, "missing_verified_deadline", "Verified event lacks a parseable deadline.")
            if not str(event["deadline_timezone"] or "").strip():
                diagnose(event_id, "missing_deadline_timezone", "Verified deadline lacks an explicit timezone.")
            if not evidence_ids:
                diagnose(event_id, "missing_deadline_evidence", "Verified event cites no document chunk.")
            if (
                deadline is not None
                and lifecycle != "closed"
                and deadline > timestamp + timedelta(days=1)
                and int(event["reminder_count"] or 0) < 1
            ):
                diagnose(event_id, "missing_deadline_reminder", "Future verified deadline has no reminder.")
        elif verification in {"verified_rolling", "verified_ongoing"}:
            if not evidence_ids:
                diagnose(
                    event_id,
                    "missing_open_ended_evidence",
                    "Open-ended verified event cites no document chunk.",
                )
            if quality_gate.get("decision") != "accepted":
                diagnose(
                    event_id,
                    "invalid_open_ended_quality_gate",
                    "Open-ended verified event did not pass the actionability quality gate.",
                )
            if int(event["reminder_count"] or 0) > 0:
                diagnose(
                    event_id,
                    "open_ended_deadline_reminder",
                    "Rolling or ongoing opportunity must not invent a deadline reminder.",
                )
            expected_lifecycle = "rolling" if verification == "verified_rolling" else "open"
            if lifecycle != expected_lifecycle:
                diagnose(
                    event_id,
                    "invalid_open_ended_lifecycle",
                    f"{verification!r} requires lifecycle {expected_lifecycle!r}.",
                )
        else:
            if event_id not in verification_events:
                diagnose(event_id, "missing_verification_task", "Unverified event has no evidence-repair task.")
            if int(event["reminder_count"] or 0) > 0:
                diagnose(event_id, "unverified_deadline_reminder", "Reminder exists for an unverified deadline.")

        expected_tracker = "closed" if lifecycle == "closed" else "active"
        if tracker_status != expected_tracker:
            diagnose(
                event_id,
                "invalid_tracker_state",
                f"Lifecycle {lifecycle!r} requires tracker status {expected_tracker!r}.",
            )

    required_verified_event_count = max(0, int(min_verified_events))
    verified_event_count = sum(
        1 for event in events if str(event["verification_status"]).startswith("verified")
    )
    if events and verified_event_count < required_verified_event_count:
        diagnose(
            "__portfolio__",
            "insufficient_verified_events",
            (
                f"Quality gate requires at least {required_verified_event_count} verified "
                f"event(s), but found {verified_event_count}."
            ),
        )

    status = "no_candidates" if not events else "partial_quality_failure" if diagnostics else "pass"
    result = {
        "status": status,
        "run_id": run_id,
        "event_count": len(events),
        "diagnostic_count": len(diagnostics),
        "diagnostics": diagnostics,
        "verified_event_count": verified_event_count,
        "required_verified_event_count": required_verified_event_count,
        "rejected_event_count": sum(
            1 for event in events if event["verification_status"] == "rejected"
        ),
        "active_tracker_count": sum(1 for event in events if event["tracker_status"] == "active"),
        "generated_at": _iso(timestamp),
    }
    artifact_root = Path(artifact_dir)
    write_json(artifact_root / "opportunity-quality.json", result)
    append_jsonl(
        artifact_root / "opportunity-events.jsonl",
        {"event": "opportunity_events.quality_checked", **result},
    )
    return result
