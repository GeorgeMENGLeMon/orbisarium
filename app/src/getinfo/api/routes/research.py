from __future__ import annotations

from typing import Annotated, Literal
import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from getinfo.api.dependencies import BackendUnavailable, ResourceNotFound
from getinfo.application.research import ResearchApplication

router = APIRouter(prefix="/research/{dataset}", tags=["research-read"])
Dataset = Literal["grounded", "synthetic"]


async def service(dataset: Dataset, request: Request, response: Response):
    factory = request.app.state.research_services.get(dataset)
    if factory is None:
        raise BackendUnavailable("research dataset is not configured; no fixture fallback")
    response.headers["x-research-dataset"] = dataset
    response.headers["x-read-contract"] = "ui-read.v0.1"
    try:
        with factory() as app:
            if app.dataset != dataset:
                raise BackendUnavailable("configured dataset mismatch")
            yield app
    except (sqlite3.Error, ValueError) as exc:
        raise BackendUnavailable("prepared research store unavailable") from exc


App = Annotated[ResearchApplication, Depends(service)]


def read(operation, *args, **kwargs):
    try:
        return operation(*args, **kwargs)
    except LookupError as exc:
        raise ResourceNotFound("research", str(args[0] if args else "unknown")) from exc
    except ValueError as exc:
        raise HTTPException(400, {"code": "invalid_research_query", "message": str(exc)}) from exc


@router.get("/search")
async def search(app: App, query: Annotated[str, Query(min_length=1, max_length=512)],
                 intent: Literal["library", "graph_find", "global"] = "library",
                 limit: Annotated[int, Query(ge=1, le=100)] = 20):
    return read(app.search_library, query, intent, limit)


@router.get("/entities")
async def find(app: App, query: Annotated[str, Query(min_length=1, max_length=512)],
               limit: Annotated[int, Query(ge=1, le=100)] = 20):
    return read(app.find_entity, query, limit)


@router.get("/entities/{entity_id}/snapshot")
async def snapshot(entity_id: str, app: App):
    return read(app.get_entity_snapshot, entity_id)


@router.get("/entities/{entity_id}/neighborhood")
async def neighborhood(entity_id: str, app: App, include_history: bool = False,
                       include_candidates: bool = False, include_hypotheses: bool = False,
                       max_hops: Annotated[int, Query(ge=1, le=3)] = 1,
                       node_limit: Annotated[int, Query(ge=1, le=100)] = 20):
    return read(app.get_local_neighborhood, entity_id, include_history=include_history,
                include_candidates=include_candidates, include_hypotheses=include_hypotheses,
                max_hops=max_hops, node_limit=node_limit)


@router.get("/signals")
async def signals(app: App, entity_id: str | None = None):
    return read(app.get_signals, entity_id)


@router.get("/signals/{signal_id}")
async def signal(signal_id: str, app: App):
    return read(app.get_signal, signal_id)


@router.get("/questions")
async def questions(app: App, entity_id: str | None = None):
    return read(app.list_research_questions, entity_id)


@router.get("/questions/{question_id}")
async def question(question_id: str, app: App):
    return read(app.get_research_question, question_id)


@router.get("/threads/{thread_id}")
async def thread(thread_id: str, app: App):
    return read(app.get_research_thread, thread_id)


@router.get("/document-versions/{version_id}")
async def document(version_id: str, app: App):
    return read(app.get_document_version, version_id)


@router.get("/repository-documents/{document_id}")
async def repository_document(document_id: str, app: App):
    return read(app.get_repository_document, document_id)


@router.get("/sources/resolve")
async def source_pointer(app: App, record: Annotated[str, Query(min_length=1, max_length=2048)],
                         path: Annotated[str, Query(max_length=2048)] = ""):
    # Resolves only stored provenance, never a caller-selected filesystem path.
    ref = {"record": record, "path": path}
    return {"ref": ref, "value": read(app.resolve_source, ref)}


@router.get("/evidence/{evidence_id}")
async def evidence(evidence_id: str, app: App):
    return read(app.get_evidence, evidence_id)


@router.get("/relations/{relation_id}")
async def relation(relation_id: str, app: App):
    return read(app.get_relation, relation_id)


@router.get("/assertions/{assertion_id}/revisions/{revision}")
async def assertion(assertion_id: str, app: App, revision: int):
    return read(app.get_assertion, assertion_id, revision)
