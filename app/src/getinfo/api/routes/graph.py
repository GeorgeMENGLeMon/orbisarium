from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from getinfo.api.dependencies import ControlPlaneBackend, get_backend
from getinfo.api.routes._common import detail_response, list_response
from getinfo.api.schemas import PaginatedResponse


router = APIRouter(prefix="/graph", tags=["graph"])


@router.get("", response_model=PaginatedResponse)
def list_graph_edges(
    request: Request,
    backend: Annotated[ControlPlaneBackend, Depends(get_backend)],
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: str | None = None,
    edge_type: str | None = None,
    entity_id: str | None = None,
):
    return list_response(
        request,
        backend,
        resource="graph",
        limit=limit,
        cursor=cursor,
        filters={"edge_type": edge_type, "entity_id": entity_id},
    )


@router.get("/{node_id}")
def get_graph_neighborhood(
    node_id: str,
    request: Request,
    backend: Annotated[ControlPlaneBackend, Depends(get_backend)],
):
    return detail_response(
        request,
        resource="graph",
        result=backend.get_resource("graph", node_id),
    )
