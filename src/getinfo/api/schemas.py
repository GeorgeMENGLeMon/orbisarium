from __future__ import annotations

import base64
import hashlib
import json
from dataclasses import asdict, is_dataclass
from datetime import date, datetime
from enum import Enum
from typing import Any, Mapping, Sequence

from pydantic import BaseModel, ConfigDict, Field


MAX_PAGE_SIZE = 100
DEFAULT_PAGE_SIZE = 25


class ApiMeta(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    status: str
    resource: str | None = None
    issues: list[str] = Field(default_factory=list)
    request_id: str


class PageMeta(BaseModel):
    limit: int
    returned: int
    next_cursor: str | None
    snapshot: str


class ErrorBody(BaseModel):
    code: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class ErrorEnvelope(BaseModel):
    error: ErrorBody
    meta: dict[str, Any]


class PaginatedResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    items: list[dict[str, Any]]
    page: PageMeta
    meta: ApiMeta = Field(alias="_meta")


class OverviewResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    runtime: dict[str, Any]
    alerts: list[dict[str, Any]]
    active_dossiers: int
    research_budget: dict[str, Any]
    latest_outputs: list[dict[str, Any]]
    source_count: int | None = None
    meta: ApiMeta = Field(alias="_meta")


class SourceDocumentResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    id: str
    clean_content: str | None
    source_url: str | None
    title: str | None = None
    author: str | None
    publisher: str | None = None
    captured_at: str | None
    content_hash: str | None
    capture_method: str | None
    access_scope: str | None
    versions: list[dict[str, Any]]
    provenance: dict[str, Any]
    meta: ApiMeta = Field(alias="_meta")


class ProfileResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    identity: dict[str, Any]
    channels: list[dict[str, Any]]
    affiliation_timeline: list[dict[str, Any]]
    research_topics: list[str]
    works: dict[str, Any] | list[Any]
    graph: dict[str, Any]
    recent_changes: list[Any]
    why_tracked: str
    unresolved_claims: list[dict[str, Any]]
    history: dict[str, Any] | None = None
    meta: ApiMeta = Field(alias="_meta")


class DossierWorkspaceResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    summary: dict[str, Any]
    evidence: dict[str, Any]
    timeline: dict[str, Any]
    graph: dict[str, Any]
    paper_atlas: dict[str, Any]
    questions: dict[str, Any]
    hypotheses: dict[str, Any]
    experiments: dict[str, Any]
    forecasts: dict[str, Any]
    review_history: dict[str, Any]
    outputs: dict[str, Any]
    actions: dict[str, Any]
    meta: ApiMeta = Field(alias="_meta")


def jsonable(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json", by_alias=True)
    if is_dataclass(value) and not isinstance(value, type):
        return jsonable(asdict(value))
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Mapping):
        return {str(key): jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [jsonable(item) for item in value]
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def snapshot_id(resource: str, filters: Mapping[str, str], items: Sequence[Any]) -> str:
    payload = {
        "resource": resource,
        "filters": dict(sorted(filters.items())),
        "items": jsonable(items),
    }
    canonical = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]


def encode_cursor(*, offset: int, snapshot: str) -> str:
    payload = json.dumps(
        {"offset": offset, "snapshot": snapshot, "v": 1},
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")


def decode_cursor(cursor: str) -> tuple[int, str]:
    try:
        padding = "=" * (-len(cursor) % 4)
        payload = json.loads(
            base64.urlsafe_b64decode(cursor + padding).decode("utf-8")
        )
        if payload.get("v") != 1:
            raise ValueError("unsupported cursor version")
        offset = int(payload["offset"])
        snapshot = str(payload["snapshot"])
        if offset < 0 or not snapshot:
            raise ValueError("invalid cursor payload")
        return offset, snapshot
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise ValueError("invalid cursor") from exc
