from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from getinfo.api.dependencies import ControlPlaneBackend, get_backend
from getinfo.api.routes._common import detail_response, list_response
from getinfo.api.schemas import PaginatedResponse


router = APIRouter(prefix="/foresight", tags=["foresight"])


@router.get("", response_model=PaginatedResponse)
def list_foresight_items(
    request: Request,
    backend: Annotated[ControlPlaneBackend, Depends(get_backend)],
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: str | None = None,
    status: str | None = None,
    horizon: str | None = None,
    dossier_id: str | None = None,
):
    return list_response(
        request,
        backend,
        resource="foresight",
        limit=limit,
        cursor=cursor,
        filters={"status": status, "horizon": horizon, "dossier_id": dossier_id},
    )


@router.get("/{forecast_id}")
def get_foresight_item(
    forecast_id: str,
    request: Request,
    backend: Annotated[ControlPlaneBackend, Depends(get_backend)],
):
    return detail_response(
        request,
        resource="foresight",
        result=backend.get_resource("foresight", forecast_id),
    )
