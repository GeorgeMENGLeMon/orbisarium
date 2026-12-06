from __future__ import annotations

from typing import Any

from fastapi import HTTPException, Request

from getinfo.api.dependencies import (
    BackendResult,
    ControlPlaneBackend,
    InvalidCursor,
)
from getinfo.api.schemas import decode_cursor, encode_cursor, jsonable, snapshot_id


COMMON_QUERY_PARAMS = frozenset({"limit", "cursor"})


def _request_id(request: Request) -> str:
    return str(getattr(request.state, "request_id", "unknown"))


def detail_response(
    request: Request,
    *,
    resource: str,
    result: BackendResult,
) -> dict[str, Any]:
    payload = jsonable(result.data)
    if not isinstance(payload, dict):
        payload = {"data": payload}
    payload["_meta"] = {
        "status": result.status,
        "resource": resource,
        "issues": list(result.issues),
        "request_id": _request_id(request),
    }
    return payload


def list_response(
    request: Request,
    backend: ControlPlaneBackend,
    *,
    resource: str,
    limit: int,
    cursor: str | None,
    filters: dict[str, str | None],
) -> dict[str, Any]:
    allowed = COMMON_QUERY_PARAMS | frozenset(filters)
    unknown = sorted(set(request.query_params) - allowed)
    if unknown:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "unknown_query_parameter",
                "parameters": unknown,
            },
        )
    active_filters = {
        key: value
        for key, value in filters.items()
        if value is not None and str(value).strip()
    }
    oversized = sorted(
        key for key, value in active_filters.items() if len(str(value)) > 256
    )
    if oversized:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "filter_too_long",
                "parameters": oversized,
            },
        )
    result = backend.list_resource(resource, filters=active_filters)
    items = jsonable(result.data)
    if not isinstance(items, list):
        raise RuntimeError(f"{resource} list backend returned a non-list payload")
    snapshot = snapshot_id(resource, active_filters, items)
    offset = 0
    if cursor:
        if len(cursor) > 1024:
            raise InvalidCursor("cursor exceeds the maximum encoded length")
        try:
            offset, expected_snapshot = decode_cursor(cursor)
        except ValueError as exc:
            raise InvalidCursor("invalid cursor") from exc
        if expected_snapshot != snapshot:
            raise InvalidCursor("cursor snapshot no longer matches the resource")
        if offset > len(items):
            raise InvalidCursor("cursor offset is outside the resource")
    page_items = items[offset : offset + limit]
    next_offset = offset + len(page_items)
    next_cursor = (
        encode_cursor(offset=next_offset, snapshot=snapshot)
        if next_offset < len(items)
        else None
    )
    return {
        "items": page_items,
        "page": {
            "limit": limit,
            "returned": len(page_items),
            "next_cursor": next_cursor,
            "snapshot": snapshot,
        },
        "_meta": {
            "status": result.status,
            "resource": resource,
            "issues": list(result.issues),
            "request_id": _request_id(request),
        },
    }
