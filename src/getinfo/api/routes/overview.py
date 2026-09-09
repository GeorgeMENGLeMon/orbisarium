from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from getinfo.api.dependencies import ControlPlaneBackend, get_backend
from getinfo.api.routes._common import detail_response
from getinfo.api.schemas import OverviewResponse


router = APIRouter(tags=["overview"])


@router.get("/overview", response_model=OverviewResponse)
def get_overview(
    request: Request,
    backend: Annotated[ControlPlaneBackend, Depends(get_backend)],
):
    return detail_response(
        request,
        resource="overview",
        result=backend.read_overview(),
    )
