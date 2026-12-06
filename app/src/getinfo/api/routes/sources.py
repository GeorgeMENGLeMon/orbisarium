from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from getinfo.api.dependencies import ControlPlaneBackend, get_backend
from getinfo.api.routes._common import detail_response, list_response
from getinfo.api.schemas import PaginatedResponse, SourceDocumentResponse


router = APIRouter(prefix="/sources", tags=["sources"])


@router.get("", response_model=PaginatedResponse)
def list_sources(
    request: Request,
    backend: Annotated[ControlPlaneBackend, Depends(get_backend)],
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: str | None = None,
    status: str | None = None,
    source_type: str | None = None,
    privacy_scope: str | None = None,
    q: str | None = None,
):
    return list_response(
        request,
        backend,
        resource="sources",
        limit=limit,
        cursor=cursor,
        filters={
            "status": status,
            "source_type": source_type,
            "privacy_scope": privacy_scope,
            "q": q,
        },
    )


@router.get("/documents/{document_id}", response_model=SourceDocumentResponse)
def get_source_document(
    document_id: str,
    request: Request,
    backend: Annotated[ControlPlaneBackend, Depends(get_backend)],
):
    return detail_response(
        request,
        resource="source_documents",
        result=backend.get_resource("source_documents", document_id),
    )


@router.get("/{source_id}")
def get_source(
    source_id: str,
    request: Request,
    backend: Annotated[ControlPlaneBackend, Depends(get_backend)],
):
    return detail_response(
        request,
        resource="sources",
        result=backend.get_resource("sources", source_id),
    )
