from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from getinfo.api.dependencies import ControlPlaneBackend, get_backend
from getinfo.api.routes._common import detail_response, list_response
from getinfo.api.schemas import PaginatedResponse


router = APIRouter(prefix="/paper-atlas", tags=["paper-atlas"])


@router.get("", response_model=PaginatedResponse)
def list_paper_atlases(
    request: Request,
    backend: Annotated[ControlPlaneBackend, Depends(get_backend)],
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: str | None = None,
    dossier_id: str | None = None,
    q: str | None = None,
):
    return list_response(
        request,
        backend,
        resource="paper_atlas",
        limit=limit,
        cursor=cursor,
        filters={"dossier_id": dossier_id, "q": q},
    )


@router.get("/{atlas_id}")
def get_paper_atlas(
    atlas_id: str,
    request: Request,
    backend: Annotated[ControlPlaneBackend, Depends(get_backend)],
):
    return detail_response(
        request,
        resource="paper_atlas",
        result=backend.get_resource("paper_atlas", atlas_id),
    )
