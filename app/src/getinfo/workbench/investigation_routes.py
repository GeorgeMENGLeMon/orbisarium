"""FastAPI routes exposing the pluggable InvestigationService on Workbench."""
from __future__ import annotations

from typing import Callable
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictStr

from .agent_runtime import AuthorizedSource, InvestigationService


class SourceSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    itemId: StrictStr = Field(min_length=1, max_length=200)
    versionId: StrictStr = Field(min_length=1, max_length=200)


class InvestigationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: StrictStr = Field(min_length=1, max_length=1000)
    sources: list[SourceSelection] = Field(min_length=1, max_length=6)
    allowExternal: StrictBool = False


def install_investigation_routes(
    app,
    service: InvestigationService,
    resolve_source: Callable[[str, str], AuthorizedSource],
    *,
    prefix: str = "/api/v1/workbench/agent-investigations",
):
    @app.get(prefix + "/status")
    def investigation_status():
        return service.status()

    @app.get(prefix)
    def list_investigations():
        return {"items": service.list_runs()}

    @app.get(prefix + "/{run_id}")
    def read_investigation(run_id: str):
        try:
            return service.get_run(run_id)
        except KeyError:
            raise HTTPException(404, "Investigation draft not found")

    @app.post(prefix, status_code=201)
    def create_investigation(payload: InvestigationRequest):
        seen: set[tuple[str, str]] = set()
        resolved: list[AuthorizedSource] = []
        for sel in payload.sources:
            key = (sel.itemId, sel.versionId)
            if key in seen:
                continue
            seen.add(key)
            try:
                resolved.append(resolve_source(sel.itemId, sel.versionId))
            except KeyError:
                raise HTTPException(404, f"Source not found: {sel.itemId}")
            except ValueError as exc:
                raise HTTPException(409, str(exc))
        try:
            return service.run(
                question=payload.question,
                sources=resolved,
                allow_external=payload.allowExternal,
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        except RuntimeError as exc:
            raise HTTPException(503, str(exc))
        except TimeoutError as exc:
            raise HTTPException(504, str(exc))
