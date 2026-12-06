from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from getinfo.api.dependencies import ControlPlaneBackend, get_backend
from getinfo.api.routes._common import detail_response, list_response
from getinfo.api.schemas import DossierWorkspaceResponse, PaginatedResponse


router = APIRouter(prefix="/dossiers", tags=["dossiers"])


@router.get("", response_model=PaginatedResponse)
def list_dossiers(
    request: Request,
    backend: Annotated[ControlPlaneBackend, Depends(get_backend)],
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: str | None = None,
    status: str | None = None,
    priority: str | None = None,
    q: str | None = None,
):
    return list_response(
        request,
        backend,
        resource="dossiers",
        limit=limit,
        cursor=cursor,
        filters={"status": status, "priority": priority, "q": q},
    )


@router.get("/{dossier_id}", response_model=DossierWorkspaceResponse)
def get_dossier(
    dossier_id: str,
    request: Request,
    backend: Annotated[ControlPlaneBackend, Depends(get_backend)],
):
    return detail_response(
        request,
        resource="dossiers",
        result=backend.get_resource("dossiers", dossier_id),
    )
