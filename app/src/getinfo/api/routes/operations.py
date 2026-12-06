from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from getinfo.api.dependencies import ControlPlaneBackend, get_backend
from getinfo.api.routes._common import detail_response, list_response
from getinfo.api.schemas import PaginatedResponse


router = APIRouter(prefix="/operations", tags=["operations"])


@router.get("", response_model=PaginatedResponse)
def list_operations(
    request: Request,
    backend: Annotated[ControlPlaneBackend, Depends(get_backend)],
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: str | None = None,
    status: str | None = None,
):
    return list_response(
        request,
        backend,
        resource="operations",
        limit=limit,
        cursor=cursor,
        filters={"status": status},
    )


@router.get("/{operation_id}")
def get_operation(
    operation_id: str,
    request: Request,
    backend: Annotated[ControlPlaneBackend, Depends(get_backend)],
):
    return detail_response(
        request,
        resource="operations",
        result=backend.get_resource("operations", operation_id),
    )
