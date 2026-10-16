from __future__ import annotations

import uuid
from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from getinfo.api.dependencies import (
    BackendUnavailable,
    ControlPlaneBackend,
    InvalidCursor,
    ResourceNotFound,
    backend_from_runtime,
)
from getinfo.api.routes import register_routes
from getinfo.api.schemas import jsonable
from getinfo.application.research import ResearchApplication
from getinfo.runtime.context import RuntimeContext


def _request_id(request: Request) -> str:
    return str(getattr(request.state, "request_id", uuid.uuid4().hex))


def _error_response(
    request: Request,
    *,
    status_code: int,
    code: str,
    message: str,
    details: dict[str, Any] | None = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "error": {
                "code": code,
                "message": message,
                "details": jsonable(details or {}),
            },
            "meta": {"request_id": _request_id(request)},
        },
    )


def create_app(
    runtime_context: ControlPlaneBackend | RuntimeContext | None = None,
    *,
    research_services: Mapping[str, Callable[[], AbstractContextManager[ResearchApplication]]] | None = None,
    profile: Literal["legacy", "workbench"] = "legacy",
) -> FastAPI:
    app = FastAPI(
        title="GetInformation Workbench" if profile == "workbench" else "GetInformation Control Plane",
        version="1.0",
        description=(
            "Versioned, read-first API over the GetInformation private research OS. "
            "Unavailable repository capabilities are returned as explicit degraded sections."
        ),
    )
    app.state.runtime_context = runtime_context
    app.state.control_plane_backend = backend_from_runtime(runtime_context)
    app.state.research_services = dict(research_services or {})

    @app.middleware("http")
    async def request_identity(request: Request, call_next):
        supplied_request_id = request.headers.get("x-request-id", "").strip()
        request.state.request_id = (
            supplied_request_id[:128] if supplied_request_id else uuid.uuid4().hex
        )
        response = await call_next(request)
        response.headers["x-request-id"] = request.state.request_id
        return response

    @app.exception_handler(ResourceNotFound)
    async def resource_not_found(request: Request, exc: ResourceNotFound):
        return _error_response(
            request,
            status_code=404,
            code="resource_not_found",
            message=str(exc),
            details={
                "resource": exc.resource,
                "resource_id": exc.resource_id,
            },
        )

    @app.exception_handler(InvalidCursor)
    async def invalid_cursor(request: Request, exc: InvalidCursor):
        return _error_response(
            request,
            status_code=400,
            code="invalid_cursor",
            message=str(exc),
        )

    @app.exception_handler(BackendUnavailable)
    async def backend_unavailable(request: Request, exc: BackendUnavailable):
        return _error_response(
            request,
            status_code=503,
            code="backend_unavailable",
            message=str(exc),
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        return _error_response(
            request,
            status_code=422,
            code="request_validation_failed",
            message="request validation failed",
            details={"errors": jsonable(exc.errors())},
        )

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        detail = exc.detail
        code = (
            str(detail.get("code"))
            if isinstance(detail, dict) and detail.get("code")
            else "http_error"
        )
        return _error_response(
            request,
            status_code=exc.status_code,
            code=code,
            message=(
                str(detail)
                if not isinstance(detail, dict)
                else str(detail.get("message") or code)
            ),
            details=detail if isinstance(detail, dict) else {},
        )

    @app.exception_handler(Exception)
    async def unhandled_error(request: Request, exc: Exception):
        return _error_response(
            request,
            status_code=500,
            code="internal_error",
            message="control-plane request failed",
            details={"error_type": type(exc).__name__},
        )

    @app.get("/healthz", tags=["health"])
    def healthz(request: Request):
        result = app.state.control_plane_backend.health()
        payload = jsonable(result.data)
        if not isinstance(payload, dict):
            payload = {"status": result.status, "data": payload}
        payload["_meta"] = {
            "status": result.status,
            "issues": list(result.issues),
            "request_id": _request_id(request),
        }
        return payload

    @app.get("/readyz", tags=["health"])
    def readyz(request: Request):
        result = app.state.control_plane_backend.readiness()
        payload = jsonable(result.data)
        if not isinstance(payload, dict):
            payload = {"status": result.status, "data": payload}
        payload["_meta"] = {
            "status": result.status,
            "issues": list(result.issues),
            "request_id": _request_id(request),
        }
        status_code = 200 if result.status in {"ok", "degraded"} else 503
        return JSONResponse(status_code=status_code, content=payload)

    register_routes(app, profile=profile)
    if research_services is not None:
        from getinfo.api.routes.research import router
        app.include_router(router, prefix="/api/v1")
    return app
