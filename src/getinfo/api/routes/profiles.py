from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request

from getinfo.api.dependencies import ControlPlaneBackend, get_backend
from getinfo.api.routes._common import detail_response, list_response
from getinfo.api.schemas import PaginatedResponse, ProfileResponse


router = APIRouter(prefix="/profiles", tags=["profiles"])


def _list_profiles(
    kind: Literal["people", "organizations"],
    request: Request,
    backend: ControlPlaneBackend,
    *,
    limit: int,
    cursor: str | None,
    status: str | None,
    q: str | None,
):
    return list_response(
        request,
        backend,
        resource=f"profiles_{kind}",
        limit=limit,
        cursor=cursor,
        filters={"status": status, "q": q},
    )


@router.get("/people", response_model=PaginatedResponse)
def list_people(
    request: Request,
    backend: Annotated[ControlPlaneBackend, Depends(get_backend)],
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: str | None = None,
    status: str | None = None,
    q: str | None = None,
):
    return _list_profiles(
        "people",
        request,
        backend,
        limit=limit,
        cursor=cursor,
        status=status,
        q=q,
    )


@router.get("/people/{person_id}", response_model=ProfileResponse)
def get_person_profile(
    person_id: str,
    request: Request,
    backend: Annotated[ControlPlaneBackend, Depends(get_backend)],
):
    return detail_response(
        request,
        resource="profiles_people",
        result=backend.get_resource("profiles_people", person_id),
    )


@router.get("/organizations", response_model=PaginatedResponse)
def list_organizations(
    request: Request,
    backend: Annotated[ControlPlaneBackend, Depends(get_backend)],
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: str | None = None,
    status: str | None = None,
    q: str | None = None,
):
    return _list_profiles(
        "organizations",
        request,
        backend,
        limit=limit,
        cursor=cursor,
        status=status,
        q=q,
    )


@router.get("/organizations/{organization_id}", response_model=ProfileResponse)
def get_organization_profile(
    organization_id: str,
    request: Request,
    backend: Annotated[ControlPlaneBackend, Depends(get_backend)],
):
    return detail_response(
        request,
        resource="profiles_organizations",
        result=backend.get_resource("profiles_organizations", organization_id),
    )
