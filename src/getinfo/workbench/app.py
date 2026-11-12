from __future__ import annotations

import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from fastapi import HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from filelock import FileLock
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from getinfo.api.app import create_app
from getinfo.runtime.context import RuntimeContext
from getinfo.sources.identity import canonicalize_url
from getinfo.workbench.jobs import JobRunner
from getinfo.workbench.store import WorkbenchStore


class ImportRequest(BaseModel):
    url: str = Field(min_length=1, max_length=4096)


class ReadingState(BaseModel):
    read: bool | None = None
    saved: bool | None = None
    position: float | None = Field(default=None, ge=0, le=10_000_000, allow_inf_nan=False)
    versionId: str | None = None
    selected: bool | None = None


class AnnotationCreate(BaseModel):
    versionId: str = Field(min_length=1, max_length=200)
    bodyHash: str = Field(min_length=64, max_length=64)
    blockId: str = Field(min_length=1, max_length=100)
    startOffset: int = Field(ge=0)
    endOffset: int = Field(gt=0)
    quoteText: str = Field(min_length=1, max_length=5000)
    note: str | None = Field(default=None, max_length=4000)


class AnnotationUpdate(BaseModel):
    note: str | None = Field(default=None, max_length=4000)


def create_workbench_app(root: Path, *, start_worker=True, research_services=None, discovery_worker_python=None,
                         discovery_read_only=False, public_collection=False, local_workpad=False):
    if local_workpad and (public_collection or discovery_worker_python):
        raise ValueError('Local workpad cannot enable collection or native execution')
    if local_workpad:
        start_worker = False
    if public_collection:
        from getinfo.workbench.collection import mark_workspace
        mark_workspace(root)
    if discovery_worker_python or discovery_read_only:
        protected = (Path.home() / ".local/share/getinformation/workbench").resolve()
        if Path(root).expanduser().resolve().is_relative_to(protected):
            raise ValueError("Use a verified isolated workspace for discovery acceptance, not the protected Workbench")
        if research_services:
            raise ValueError("Discovery uses shared Workbench sources; do not also configure a separate prepared store")
    store = WorkbenchStore(root)
    investigator = None
    if discovery_worker_python or discovery_read_only:
        from getinfo.discovery.materials import WorkspaceResearch
        workspace = WorkspaceResearch(store)
        with workspace.application():
            pass
        research_services = {"grounded": lambda: workspace.application(read_only=True)}
        if discovery_worker_python:
            from getinfo.discovery.runner import InvestigationRunner
            investigator = InvestigationRunner(store, worker_python=discovery_worker_python)
    repo = Path(__file__).resolve().parents[3]
    context = RuntimeContext.from_environment(
        repo,
        env={
            "GETINFO_ENV": "development",
            "GETINFO_HOME": str(store.root),
            "GETINFO_DATA_ROOT": str(store.root / "data"),
            "GETINFO_ARTIFACT_ROOT": str(store.root / "artifacts/runs"),
            "GETINFO_REPORT_ROOT": str(store.root / "reports"),
            "GETINFO_RUNTIME_STATE_DB": str(store.db),
        },
    )
    app = create_app(context, research_services=research_services or {}, profile="workbench")
    app.state.workbench = store
    app.state.runner = runner = JobRunner(store, investigator=investigator)
    collection = None
    if public_collection:
        from getinfo.workbench.collection import Collection
        collection = Collection(store)
        collection.routes(app)
        from getinfo.workbench.collection import PublicSession
        from getinfo.workbench.ingest import capture

        # Pasted URLs in this mode obey the same robots gate. No discovery of
        # additional URLs or standing authorization follows from an import.
        runner.importer = lambda url: capture(url, fetcher=PublicSession(runner.stop))
    from getinfo.discovery.routes import install_routes
    install_routes(app, store, enabled=bool(discovery_worker_python), readable=discovery_read_only)
    if local_workpad:
        from getinfo.workbench.research_notes import install_routes as install_note_routes
        install_note_routes(app, store)
    token = secrets.token_urlsafe(32)
    server_lock = FileLock(str(store.root / "server.lock"), timeout=0)

    @asynccontextmanager
    async def lifespan(_app):
        with server_lock:
            store.recover_jobs()
            if start_worker:
                runner.start()
            try:
                if collection:
                    collection.startup()
                yield
            finally:
                if collection:
                    collection.close()
                runner.close()

    app.router.lifespan_context = lifespan
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.middleware("http")
    async def local_boundary(request: Request, call_next):
        origin = request.headers.get("origin")
        expected = f"{request.url.scheme}://{request.headers.get('host')}"
        if request.headers.get("sec-fetch-site") == "cross-site" or (origin and origin != expected):
            return JSONResponse(
                {"error": {"message": "Cross-origin access is disabled"}}, status_code=403
            )
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            if local_workpad:
                import re
                path = request.url.path
                allowed = (
                    request.method == 'POST' and path == '/api/v1/workbench/workpad/notes'
                    or request.method == 'PATCH' and re.fullmatch(r'/api/v1/workbench/events/[^/]+/state', path)
                )
                if not allowed:
                    return JSONResponse({'error': {'message': 'This workpad only saves manual notes and reading state'}}, status_code=403)
            if (
                origin != expected
                or not secrets.compare_digest(request.headers.get("x-workbench-token", ""), token)
                or not secrets.compare_digest(request.cookies.get("workbench_session", ""), token)
            ):
                return JSONResponse(
                    {"error": {"message": "Local session required; reload the workbench"}},
                    status_code=403,
                )
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    from getinfo.workbench.research_routes import install_routes as install_research_routes
    install_research_routes(app)

    @app.exception_handler(KeyError)
    async def missing(request, exc):
        return JSONResponse({"error": {"message": "Item not found"}}, status_code=404)

    @app.exception_handler(ValueError)
    async def invalid(request, exc):
        return JSONResponse({"error": {"message": str(exc)}}, status_code=409)

    prefix = "/api/v1/workbench"

    @app.get(prefix + "/session")
    def session(response: Response):
        response.set_cookie(
            "workbench_session", token, httponly=True, samesite="strict", path="/api/v1"
        )
        return {"token": token}

    @app.get(prefix + "/timeline")
    def timeline(q: str = "", view: str = "all", entity_id: list[str] = Query(default=[], max_length=50), offset: int = 0):
        if offset < 0 or len(q) > 500 or view not in ("all", "unread", "saved"):
            raise HTTPException(422, "Invalid timeline filter")
        return store.timeline(q=q, view=view, entity_id=entity_id, offset=offset)

    @app.get(prefix + "/events/{event_id}")
    def reader(event_id: str):
        return store.reader(event_id)

    @app.get(prefix + "/events/{event_id}/evidence")
    def evidence(event_id: str):
        return store.evidence(event_id)

    @app.get(prefix + "/targets/{entity_id}")
    def target_profile(entity_id: str):
        return store.target_profile(entity_id)

    @app.get(prefix + "/library")
    def library(
        category: Literal["all", "people", "labs", "concepts", "works"] = "all",
        q: str = Query(default="", max_length=500), kind: str = "", concept: str = "",
        entity_id: str = "", limit: int = Query(default=100, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
    ):
        return store.library(category=category, q=q, kind=kind, concept=concept,
                             entity_id=entity_id, limit=limit, offset=offset)

    @app.get(prefix + "/library/concepts")
    def concepts(q: str = Query(default="", max_length=500), offset: int = Query(default=0, ge=0), limit: int = Query(default=100, ge=1, le=200)):
        return store.library(category="concepts", q=q, offset=offset, limit=limit)

    @app.get(prefix + "/library/works")
    def works(q: str = Query(default="", max_length=500), concept: str = "", entity_id: str = "", offset: int = Query(default=0, ge=0), limit: int = Query(default=100, ge=1, le=200)):
        return store.library(category="works", q=q, concept=concept, entity_id=entity_id, offset=offset, limit=limit)

    @app.get(prefix + "/events/{event_id}/annotations")
    def annotations(event_id: str):
        return store.annotations(event_id)

    @app.post(prefix + "/events/{event_id}/annotations", status_code=201)
    def create_annotation(event_id: str, payload: AnnotationCreate):
        return store.create_annotation(event_id, payload.model_dump())

    @app.patch(prefix + "/annotations/{annotation_id}")
    def update_annotation(annotation_id: str, payload: AnnotationUpdate):
        return store.update_annotation(annotation_id, payload.model_dump())

    @app.delete(prefix + "/annotations/{annotation_id}", status_code=204)
    def delete_annotation(annotation_id: str):
        store.delete_annotation(annotation_id)

    @app.patch(prefix + "/events/{event_id}/state")
    def state(event_id: str, patch: ReadingState):
        return store.set_state(event_id, patch.model_dump(exclude_none=True))

    @app.post(prefix + "/imports", status_code=202)
    def import_url(payload: ImportRequest):
        try:
            parsed = urlsplit(payload.url.strip())
            if (
                parsed.scheme not in ("https", "http")
                or not parsed.hostname
                or parsed.username
                or parsed.password
            ):
                raise ValueError()
        except ValueError:
            raise HTTPException(422, "Only public HTTP(S) article URLs are supported")
        return store.enqueue("import", {"url": canonicalize_url(payload.url)})

    @app.post(prefix + "/refresh", status_code=202)
    def refresh():
        if collection:
            return collection.start()
        return store.enqueue("refresh", {})

    @app.get(prefix + "/jobs")
    def jobs():
        return {"items": store.jobs()}

    @app.post(prefix + "/jobs/{job_id}/retry", status_code=202)
    def retry(job_id: str):
        job = store.job(job_id)
        if job["status"] not in ("failed", "partial", "interrupted"):
            raise HTTPException(409, "This job is not retryable")
        if job["kind"] == "investigation":
            if not app.state.discovery_enabled:
                raise HTTPException(503, "Manual discovery is disabled")
            return app.state.investigations.enqueue(job["payload"]["question"],
                        window_days=job["payload"]["windowDays"], previous_run_id=job_id)
        if collection and job["kind"] == "refresh":
            return collection.start()
        return store.enqueue(job["kind"], job["payload"])

    @app.get(prefix + "/sources")
    def sources():
        return {"items": store.source_health()}

    return app
