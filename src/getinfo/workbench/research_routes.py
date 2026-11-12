from __future__ import annotations

import sqlite3
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from getinfo.api.dependencies import BackendUnavailable, ResourceNotFound
from getinfo.api.routes.research import read
from getinfo.application.research import ResearchApplication
from getinfo.workbench.research import article_application


router = APIRouter(prefix="/api/v1/workbench/research/grounded", tags=["workbench-research-read"])


def install_routes(app):
    app.include_router(router)

    @app.middleware("http")
    async def contract_headers(request: Request, call_next):
        response = await call_next(request)
        if request.url.path.startswith(router.prefix + "/"):
            response.headers["x-research-dataset"] = "grounded"
            response.headers["x-research-store"] = "workbench"
            response.headers["x-read-contract"] = "ui-read.v0.1"
        return response


async def service(request: Request):
    try:
        with article_application(request.app.state.workbench) as app:
            yield app
    except (sqlite3.Error, ValueError) as exc:
        raise BackendUnavailable("local Workbench research store unavailable") from exc


App = Annotated[ResearchApplication, Depends(service)]


@router.get("/entities/{entity_id}/snapshot")
async def snapshot(entity_id: str, app: App):
    return read(app.get_entity_snapshot, entity_id)


@router.get("/documents/{document_id}/event")
async def document_event(document_id: str, app: App):
    read(app.get_entity_snapshot, document_id)
    row = app.journal.connection.execute(
        "SELECT i.id, i.document_id, i.version_id FROM wb_items i "
        "JOIN source_document_versions_v2 v ON v.id=i.version_id AND v.document_id=i.document_id "
        "WHERE i.document_id=? AND v.privacy_scope='public' ORDER BY i.id LIMIT 1",
        (document_id,)).fetchone()
    if row is None:
        raise ResourceNotFound("research", document_id)
    return {"eventId": row["id"], "documentId": row["document_id"], "versionId": row["version_id"]}


@router.get("/entities/{entity_id}/neighborhood")
async def neighborhood(entity_id: str, app: App, include_history: bool = False,
                       include_candidates: bool = False, include_hypotheses: bool = False,
                       max_hops: Annotated[int, Query(ge=1, le=3)] = 1,
                       node_limit: Annotated[int, Query(ge=1, le=100)] = 20):
    return read(app.get_local_neighborhood, entity_id, include_history=include_history,
                include_candidates=include_candidates, include_hypotheses=include_hypotheses,
                max_hops=max_hops, node_limit=node_limit)


@router.get("/relations/{relation_id}")
async def relation(relation_id: str, app: App):
    return read(app.get_relation, relation_id)


@router.get("/evidence/{evidence_id}")
async def evidence(evidence_id: str, app: App):
    return read(app.get_evidence, evidence_id)


@router.get("/assertions/{assertion_id}/revisions/{revision}")
async def assertion(assertion_id: str, revision: int, app: App):
    return read(app.get_assertion, assertion_id, revision)


@router.get("/signals")
async def signals(app: App, entity_id: str | None = None):
    return read(app.get_signals, entity_id)


@router.get("/signals/{signal_id}")
async def signal(signal_id: str, app: App):
    return read(app.get_signal, signal_id)


@router.get("/repository-documents/{document_id}")
async def repository_document(document_id: str, app: App):
    ref = read(app.get_repository_document, document_id)
    read(app.resolve_source, ref)
    return ref


@router.get("/sources/resolve")
async def source_pointer(app: App, record: Annotated[str, Query(min_length=1, max_length=2048)],
                         path: Annotated[str, Query(max_length=2048)] = ""):
    ref = {"record": record, "path": path}
    return {"ref": ref, "value": read(app.resolve_source, ref)}


@router.get("/document-versions/{version_id}")
async def document_version(version_id: str, app: App):
    if version_id not in app.journal.versions:
        raise ResourceNotFound("research", version_id)
    return read(app.get_document_version, version_id)
