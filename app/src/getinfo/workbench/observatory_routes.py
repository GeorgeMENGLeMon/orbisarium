"""SQLite overlay persistence and FastAPI routes for Observatory + Living Library.

All writes strictly target the writable overlay/state `WorkbenchStore` (D2) — never
the read-only personal archive (D1). Zero background timers, zero silent subscriptions,
and mandatory explicit human review before committing drafted profiles.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Annotated, Any, Callable, Literal
from uuid import uuid4

from fastapi import HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, StringConstraints

from getinfo.sources.identity import canonicalize_url
from getinfo.utils import utc_now
from getinfo.workbench.observatory import (
    SOURCE_ROLE_LABELS,
    CaptureStatus,
    VerificationStatus,
    build_observatory_draft,
    get_issue_brief,
    list_issue_briefs,
    normalize_channel_entry_url,
    search_observatory_profiles,
)
from getinfo.workbench.reading_library import channel_key

OBSERVATORY_OVERLAY_SCHEMA = """
CREATE TABLE IF NOT EXISTS wb_library_reading_progress (
    profile_id TEXT NOT NULL,
    step_id TEXT NOT NULL,
    completed INTEGER NOT NULL CHECK (completed IN (0, 1)),
    updated_at TEXT NOT NULL,
    PRIMARY KEY (profile_id, step_id)
);
CREATE TABLE IF NOT EXISTS wb_observatory_dossiers (
    profile_id TEXT PRIMARY KEY,
    dossier_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS wb_observatory_channel_meta (
    profile_id TEXT NOT NULL,
    url_key TEXT NOT NULL,
    meta_json TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (profile_id, url_key)
);
"""


class ReadingProgressRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stepId: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    completed: bool


class ObservatoryDraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    input: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    kind: Literal["auto", "person", "organization"] = "auto"
    notes: str = Field(default="", max_length=2000)


class ReviewedChannelInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["website", "blog", "x", "scholar", "github", "rss", "other"] = "website"
    url: HttpUrl
    sourceRole: str = Field(default="homepage_identity", max_length=64)
    captureStatus: CaptureStatus = "unverified"
    verificationStatus: VerificationStatus = "unverified"
    note: str | None = Field(default=None, max_length=500)
    selected: bool = False


class ReviewedReadingStepInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str | None = Field(default=None, max_length=120)
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
    url: str | None = Field(default=None, max_length=500)
    why: str = Field(default="", max_length=600)


class ObservatoryDraftCommitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    draftId: str | None = Field(default=None, max_length=120)
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    kind: Literal["person", "organization"]
    disambiguation: str | None = Field(default=None, max_length=500)
    why: str | None = Field(default=None, max_length=1000)
    topics: list[str] = Field(default_factory=list, max_length=20)
    researchThread: str | None = Field(default=None, max_length=1500)
    openQuestions: list[str] = Field(default_factory=list, max_length=20)
    readingOrder: list[ReviewedReadingStepInput] = Field(default_factory=list, max_length=20)
    channels: list[ReviewedChannelInput] = Field(default_factory=list, max_length=20)
    humanReviewed: bool


def ensure_observatory_schema(store) -> None:
    with store.connection() as conn:
        conn.executescript(OBSERVATORY_OVERLAY_SCHEMA)


def load_reading_progress(conn: sqlite3.Connection, profile_id: str) -> dict[str, bool]:
    rows = conn.execute(
        "SELECT step_id, completed FROM wb_library_reading_progress WHERE profile_id=?",
        (profile_id,),
    ).fetchall()
    return {r["step_id"]: bool(r["completed"]) for r in rows}


def load_all_reading_progress(conn: sqlite3.Connection) -> dict[str, dict[str, bool]]:
    result: dict[str, dict[str, bool]] = {}
    for r in conn.execute("SELECT profile_id, step_id, completed FROM wb_library_reading_progress"):
        result.setdefault(r["profile_id"], {})[r["step_id"]] = bool(r["completed"])
    return result


def load_custom_dossier(conn: sqlite3.Connection, profile_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT dossier_json FROM wb_observatory_dossiers WHERE profile_id=?",
        (profile_id,),
    ).fetchone()
    if row is None:
        return None
    try:
        return json.loads(row["dossier_json"])
    except json.JSONDecodeError:
        return None


def load_all_custom_dossiers(conn: sqlite3.Connection) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for r in conn.execute("SELECT profile_id, dossier_json FROM wb_observatory_dossiers"):
        try:
            result[r["profile_id"]] = json.loads(r["dossier_json"])
        except json.JSONDecodeError:
            continue
    return result


def load_channel_meta(conn: sqlite3.Connection, profile_id: str) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for r in conn.execute(
        "SELECT url_key, meta_json FROM wb_observatory_channel_meta WHERE profile_id=?",
        (profile_id,),
    ):
        try:
            result[r["url_key"]] = json.loads(r["meta_json"])
        except json.JSONDecodeError:
            continue
    return result


def apply_channel_meta(
    channels: list[dict[str, Any]],
    meta_by_url_key: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    if not meta_by_url_key:
        return channels
    enriched: list[dict[str, Any]] = []
    for ch in channels:
        url = str(ch.get("url") or "")
        key = normalize_channel_entry_url(url)
        meta = meta_by_url_key.get(key) or meta_by_url_key.get(canonicalize_url(url))
        if meta:
            enriched.append({**ch, **meta})
        else:
            enriched.append(ch)
    return enriched


def install_observatory_routes(
    app,
    store,
    prefix: str,
    *,
    get_catalog: Callable[[], dict[str, Any]],
    materialize_profile: Callable[[str], dict[str, Any]],
) -> None:
    """Install Observatory Issue Briefs, Homonym Search, Draft->Review->Commit, and Reading Progress routes."""
    ensure_observatory_schema(store)

    @app.get(prefix + "/observatory/issues")
    def observatory_issues():
        return {"issues": list_issue_briefs()}

    @app.get(prefix + "/observatory/issues/{issue_id}")
    def observatory_issue_detail(issue_id: str):
        brief = get_issue_brief(issue_id)
        if brief is None:
            raise HTTPException(404, f"Observatory issue not found: {issue_id}")
        return brief

    @app.get(prefix + "/observatory/search")
    def observatory_search(q: str = Query(default="", max_length=200)):
        catalog = get_catalog()
        all_profiles = [*catalog["profiles"], *catalog["candidates"]]
        return search_observatory_profiles(q, all_profiles)

    @app.post(prefix + "/observatory/drafts")
    def observatory_create_draft(req: ObservatoryDraftRequest):
        catalog = get_catalog()
        all_profiles = [*catalog["profiles"], *catalog["candidates"]]
        try:
            return build_observatory_draft(
                req.input,
                kind=req.kind,
                notes=req.notes,
                existing_profiles=all_profiles,
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.post(prefix + "/observatory/drafts/commit")
    def observatory_commit_draft(req: ObservatoryDraftCommitRequest):
        if not req.humanReviewed:
            raise HTTPException(
                422,
                "建档草案必须经过人工审阅确认（humanReviewed=true）后才能写入旁路 overlay。",
            )

        selected_channels: list[tuple[ReviewedChannelInput, str, str]] = []
        seen_keys: set[str] = set()
        for ch in req.channels:
            if not ch.selected:
                continue
            if ch.url.username is not None or ch.url.password is not None:
                raise HTTPException(422, "Channel links cannot contain credentials.")
            url_str = str(ch.url)
            ckey = channel_key(ch.kind, url_str)
            norm = normalize_channel_entry_url(url_str)
            if ckey in seen_keys or norm in seen_keys:
                continue
            seen_keys.add(ckey)
            seen_keys.add(norm)
            selected_channels.append((ch, url_str, ckey))

        today = utc_now()[:10]
        now = utc_now()
        profile_id = "obs-" + uuid4().hex[:12]

        reading_steps = []
        for idx, step in enumerate(req.readingOrder, start=1):
            step_url = step.url.strip() if step.url else None
            if step_url and not step_url.startswith(("http://", "https://")):
                raise HTTPException(422, f"Reading step URL must start with http:// or https://: {step_url}")
            reading_steps.append({
                "id": step.id or f"{profile_id}_step_{idx}",
                "order": idx,
                "title": step.title,
                "url": step_url,
                "why": step.why.strip(),
                "scopeNote": None,
                "completed": False,
            })

        topics = [t.strip() for t in req.topics if t.strip()]
        open_questions = [q.strip() for q in req.openQuestions if q.strip()]
        custom_dossier = {
            "aliases": [req.name],
            "scholarId": None,
            "checkedOn": today,
            "identityBoundary": (
                req.disambiguation.strip()
                if req.disambiguation and req.disambiguation.strip()
                else f"经人工审阅于 {today} 从 Observatory 草案建档；未启用自动订阅。"
            ),
            "disambiguation": req.disambiguation.strip() if req.disambiguation and req.disambiguation.strip() else None,
            "distinguishedFrom": [],
            "affiliations": [],
            "citationSnapshot": None,
            "researchThreads": (
                [{
                    "period": f"建档于 {today}",
                    "title": req.name,
                    "summary": req.researchThread.strip(),
                    "links": [],
                }]
                if req.researchThread and req.researchThread.strip()
                else []
            ),
            "readingOrder": reading_steps,
            "openQuestions": open_questions,
            "watchSignals": [],
            "why": req.why.strip() if req.why and req.why.strip() else None,
            "topics": topics,
            "origin": "observatory",
            "status": "deep_reviewed" if selected_channels else "candidate",
            "autoCapture": "unverified",
            "humanReviewedAt": now,
        }

        with store.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "INSERT INTO wb_stream_library_profiles VALUES (?, ?, ?)",
                (profile_id, req.name, req.kind),
            )
            for ch, url_str, ckey in selected_channels:
                # Never allow an unverified draft channel to silently claim rss_verified without a live check
                safe_capture: CaptureStatus = (
                    "unverified" if ch.captureStatus == "rss_verified" else ch.captureStatus
                )
                role = ch.sourceRole if ch.sourceRole in SOURCE_ROLE_LABELS else "other"
                conn.execute(
                    "INSERT INTO wb_stream_library_channels VALUES (?, ?, ?, ?, ?)",
                    ("channel-" + uuid4().hex[:12], profile_id, ch.kind, url_str, ckey),
                )
                meta = {
                    "sourceRole": role,
                    "sourceRoleLabel": SOURCE_ROLE_LABELS[role],
                    "captureStatus": safe_capture,
                    "verificationStatus": ch.verificationStatus,
                    "checkedOn": today,
                    "note": ch.note or "人工审阅建档时勾选加入，未启用后台自动订阅。",
                    "dedupCanonicalUrl": normalize_channel_entry_url(url_str),
                }
                conn.execute(
                    """INSERT INTO wb_observatory_channel_meta (profile_id, url_key, meta_json, updated_at)
                       VALUES (?, ?, ?, ?)
                       ON CONFLICT(profile_id, url_key) DO UPDATE SET
                         meta_json=excluded.meta_json, updated_at=excluded.updated_at""",
                    (profile_id, normalize_channel_entry_url(url_str), json.dumps(meta, ensure_ascii=False), now),
                )
            conn.execute(
                """INSERT INTO wb_observatory_dossiers (profile_id, dossier_json, updated_at)
                   VALUES (?, ?, ?)
                   ON CONFLICT(profile_id) DO UPDATE SET
                     dossier_json=excluded.dossier_json, updated_at=excluded.updated_at""",
                (profile_id, json.dumps(custom_dossier, ensure_ascii=False), now),
            )

        return materialize_profile(profile_id)

    @app.post(prefix + "/library/{profile_id}/reading-progress")
    def update_reading_progress(profile_id: str, req: ReadingProgressRequest):
        profile = materialize_profile(profile_id)
        dossier = profile.get("dossier") or {}
        steps = dossier.get("readingOrder") or []
        if not any(s.get("id") == req.stepId for s in steps):
            raise HTTPException(404, f"Reading step '{req.stepId}' not found on profile '{profile_id}'.")
        now = utc_now()
        with store.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """INSERT INTO wb_library_reading_progress (profile_id, step_id, completed, updated_at)
                   VALUES (?, ?, ?, ?)
                   ON CONFLICT(profile_id, step_id) DO UPDATE SET
                     completed=excluded.completed, updated_at=excluded.updated_at""",
                (profile_id, req.stepId, 1 if req.completed else 0, now),
            )
        updated = materialize_profile(profile_id)
        return {
            "profileId": profile_id,
            "stepId": req.stepId,
            "completed": req.completed,
            "profile": updated,
        }
