from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from getinfo.api.dependencies import ControlPlaneBackend, get_backend
from getinfo.api.routes._common import detail_response, list_response
from getinfo.api.schemas import PaginatedResponse


router = APIRouter(prefix="/agents", tags=["agents"])


@router.get("", response_model=PaginatedResponse)
def list_agents(
    request: Request,
    backend: Annotated[ControlPlaneBackend, Depends(get_backend)],
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: str | None = None,
    status: str | None = None,
    provider: str | None = None,
):
    return list_response(
        request,
        backend,
        resource="agents",
        limit=limit,
        cursor=cursor,
        filters={"status": status, "provider": provider},
    )


@router.get("/{agent_id}")
def get_agent(
    agent_id: str,
    request: Request,
    backend: Annotated[ControlPlaneBackend, Depends(get_backend)],
):
    return detail_response(
        request,
        resource="agents",
        result=backend.get_resource("agents", agent_id),
    )
